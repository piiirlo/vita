from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated

import psycopg
from cryptography.fernet import InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import Connection as SAConnection
from sqlalchemy import Inspector, inspect, or_, select
from sqlalchemy.exc import IntegrityError, NoSuchTableError
from sqlalchemy.orm import Session

from app.activity import record
from app.api.auth import CurrentUser
from app.api.projects import resolve_project
from app.browsing import read_columns
from app.crypto import encrypt_password
from app.db import get_db
from app.db_errors import friendly_db_error
from app.diagram import read_schema_diagram
from app.engines import (
    ConnectionDetails,
    check_connection,
    create_engine_for,
    details_from_connection,
)
from app.models import Connection, Dataset, User
from app.permissions import project_ids, require_admin, require_connection, require_role
from app.schemas.connections import (
    ColumnInfo,
    ConnectionCreate,
    ConnectionOut,
    ConnectionTestRequest,
    ConnectionUpdate,
    SchemaDiagram,
    TableInfo,
    TestResult,
)
from app.uploads.bootstrap import project_details, project_schema

router = APIRouter()

DbSession = Annotated[Session, Depends(get_db)]

# Schemas that only contain database internals; hidden in the browser.
SYSTEM_SCHEMAS = {
    "information_schema",
    "pg_catalog",
    "pg_toast",
    "mysql",
    "performance_schema",
    "sys",
}


# ---------- helpers ----------


def get_connection_or_404(db: Session, connection_id: int) -> Connection:
    conn = db.get(Connection, connection_id)
    if conn is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found")
    return conn


def connection_for(db: Session, user: User, connection_id: int, need: str = "editor") -> Connection:
    """The connection if the user may use it (`editor`) or change it (`owner`)."""
    conn = get_connection_or_404(db, connection_id)
    require_connection(db, user, conn, "owner" if need == "owner" else "editor")
    return conn


def _not_builtin(conn: Connection, action: str) -> None:
    if conn.builtin is not None:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            f'"{conn.name}" is managed by Vita and can\'t be {action}.',
        )


def saved_connection_details(conn: Connection, project_id: int | None = None) -> ConnectionDetails:
    """How to connect. The built-in Uploads connection with a project connects as that
    project's own role (it only reads the project's schema, Part 18); without one, as the
    shared reader, which reads nothing. Callers check the user's role in the project."""
    if conn.builtin is not None and project_id is not None:
        try:
            return project_details(project_id)
        except psycopg.Error:
            raise HTTPException(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "The Uploads database can't be reached (see the server log).",
            ) from None
    try:
        return details_from_connection(conn)
    except InvalidToken:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            "The saved password can't be decrypted. Was VITA_SECRET_KEY changed? "
            "Edit the connection and enter the password again.",
        ) from None


def _commit_or_409(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "A connection with this name already exists"
        ) from None


def _run_test(details: ConnectionDetails) -> TestResult:
    try:
        check_connection(details)
    except Exception as exc:  # any driver/network error becomes a readable message
        return TestResult(ok=False, error=friendly_db_error(exc, details))
    return TestResult(ok=True)


@contextmanager
def _inspector(details: ConnectionDetails) -> Iterator[Inspector]:
    """Yield an inspector on the user's DB; connection errors become a 400 with a clear message."""
    engine = create_engine_for(details)
    try:
        with engine.connect() as db_conn:
            yield inspect(db_conn)
    except (HTTPException, NoSuchTableError):
        raise
    except Exception as exc:  # driver/network errors, and e.g. TypeError for unknown extra options
        raise HTTPException(status.HTTP_400_BAD_REQUEST, friendly_db_error(exc, details)) from None
    finally:
        engine.dispose()


# ---------- CRUD ----------


@router.get("", response_model=list[ConnectionOut])
def list_connections(
    db: DbSession, user: CurrentUser, project_id: int | None = None
) -> list[Connection]:
    """With `project_id`: that project's connections and the built-in ones. Editors and
    owners only (viewers don't set up data)."""
    stmt = select(Connection)
    if project_id is not None:
        resolve_project(db, project_id, user=user, need="editor")
        stmt = stmt.where(or_(Connection.project_id == project_id, Connection.builtin.is_not(None)))
    else:
        allowed = project_ids(db, user, "editor")
        if allowed is not None:
            if not allowed:
                return []
            stmt = stmt.where(
                or_(Connection.project_id.in_(allowed), Connection.builtin.is_not(None))
            )
    return list(db.scalars(stmt.order_by(Connection.name)))


@router.post("", response_model=ConnectionOut, status_code=status.HTTP_201_CREATED)
def create_connection(payload: ConnectionCreate, db: DbSession, user: CurrentUser) -> Connection:
    conn = Connection(
        **payload.model_dump(exclude={"password", "project_id"}),
        project_id=resolve_project(db, payload.project_id, user=user, need="owner"),
        # Empty password = no password (NULL), not an encrypted empty string.
        password_encrypted=encrypt_password(payload.password) if payload.password else None,
    )
    db.add(conn)
    _commit_or_409(db)
    record(db, user, conn.project_id, "created", "connection", conn.id, conn.name)
    db.commit()
    db.refresh(conn)
    return conn


@router.post("/test", response_model=TestResult)
def test_unsaved_connection(
    payload: ConnectionTestRequest, db: DbSession, user: CurrentUser
) -> TestResult:
    """Test the connection form (adding or editing a connection: owners). With
    `connection_id` the saved password is used: only by an owner of that connection."""
    if payload.connection_id is not None:
        conn = connection_for(db, user, payload.connection_id, "owner")
        if conn.builtin is not None:
            require_admin(user)
    elif project_ids(db, user, "owner") == set():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a project owner can add connections.")
    password: str | None
    if payload.clear_password:
        password = None
    elif payload.password:
        password = payload.password
    elif payload.connection_id is not None:
        password = saved_connection_details(
            get_connection_or_404(db, payload.connection_id)
        ).password
    else:
        password = None
    details = ConnectionDetails(
        **payload.model_dump(exclude={"password", "clear_password", "connection_id"}),
        password=password,
    )
    return _run_test(details)


@router.get("/{connection_id}", response_model=ConnectionOut)
def get_connection(connection_id: int, db: DbSession, user: CurrentUser) -> Connection:
    return connection_for(db, user, connection_id)


@router.put("/{connection_id}", response_model=ConnectionOut)
def update_connection(
    connection_id: int, payload: ConnectionUpdate, db: DbSession, user: CurrentUser
) -> Connection:
    conn = get_connection_or_404(db, connection_id)
    if conn.builtin is None:
        require_connection(db, user, conn, "owner")
    _not_builtin(conn, "edited")
    for field, value in payload.model_dump(exclude={"password", "clear_password"}).items():
        setattr(conn, field, value)
    if payload.clear_password:
        conn.password_encrypted = None
    elif payload.password:
        conn.password_encrypted = encrypt_password(payload.password)
    # else: empty password keeps the saved one
    record(db, user, conn.project_id, "changed", "connection", conn.id, conn.name)
    _commit_or_409(db)
    db.refresh(conn)
    return conn


@router.delete("/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_connection(connection_id: int, db: DbSession, user: CurrentUser) -> Response:
    conn = get_connection_or_404(db, connection_id)
    if conn.builtin is None:
        require_connection(db, user, conn, "owner")
    _not_builtin(conn, "deleted")
    used_by = list(
        db.scalars(
            select(Dataset.name).where(Dataset.connection_id == conn.id).order_by(Dataset.name)
        )
    )
    if used_by:
        noun = "dataset" if len(used_by) == 1 else "datasets"
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            {
                "message": f"This connection is used by {len(used_by)} {noun}: "
                f"{', '.join(used_by)}. Delete those first.",
                "datasets": used_by,
            },
        )
    record(db, user, conn.project_id, "deleted", "connection", conn.id, conn.name)
    db.delete(conn)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{connection_id}/test", response_model=TestResult)
def test_saved_connection(connection_id: int, db: DbSession, user: CurrentUser) -> TestResult:
    return _run_test(saved_connection_details(connection_for(db, user, connection_id)))


# ---------- browsing ----------
#
# On the built-in Uploads connection a `project_id` says whose files to browse: it runs as
# that project's role, which only sees the project's own schema (Part 18).


def _browse_details(
    db: Session, user: User, connection_id: int, project_id: int | None
) -> tuple[Connection, ConnectionDetails]:
    conn = connection_for(db, user, connection_id)
    if conn.builtin is not None and project_id is not None:
        require_role(db, user, project_id, "editor", "Project not found")
    return conn, saved_connection_details(conn, project_id)


@router.get("/{connection_id}/schemas", response_model=list[str])
def list_schemas(
    connection_id: int, db: DbSession, user: CurrentUser, project_id: int | None = None
) -> list[str]:
    conn, details = _browse_details(db, user, connection_id, project_id)
    if conn.builtin is not None:
        # Only the project's own schema (the others' names are no business of theirs).
        return [project_schema(project_id)] if project_id is not None else []
    with _inspector(details) as insp:
        names = insp.get_schema_names()
    return sorted(n for n in names if n not in SYSTEM_SCHEMAS and not n.startswith("pg_temp"))


@router.get("/{connection_id}/schemas/{schema}/tables", response_model=list[TableInfo])
def list_tables(
    connection_id: int,
    schema: str,
    db: DbSession,
    user: CurrentUser,
    project_id: int | None = None,
) -> list[TableInfo]:
    _, details = _browse_details(db, user, connection_id, project_id)
    with _inspector(details) as insp:
        if not insp.has_schema(schema):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f'Schema "{schema}" not found')
        tables = [TableInfo(name=n, type="table") for n in insp.get_table_names(schema=schema)]
        views = [TableInfo(name=n, type="view") for n in insp.get_view_names(schema=schema)]
    return sorted(tables + views, key=lambda t: t.name)


@router.get(
    "/{connection_id}/schemas/{schema}/tables/{table}/columns",
    response_model=list[ColumnInfo],
)
def list_columns(
    connection_id: int,
    schema: str,
    table: str,
    db: DbSession,
    user: CurrentUser,
    project_id: int | None = None,
) -> list[ColumnInfo]:
    _, details = _browse_details(db, user, connection_id, project_id)
    try:
        with _inspector(details) as insp:
            db_conn = insp.bind
            assert isinstance(db_conn, SAConnection)  # _inspector inspects a connection
            return read_columns(db_conn, details.db_type, schema, table)
    except NoSuchTableError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f'Table "{schema}.{table}" not found'
        ) from None


@router.get("/{connection_id}/schemas/{schema}/diagram", response_model=SchemaDiagram)
def schema_diagram(
    connection_id: int,
    schema: str,
    db: DbSession,
    user: CurrentUser,
    project_id: int | None = None,
) -> SchemaDiagram:
    """Tables, columns and foreign keys of one schema (the Browse page's diagram view)."""
    _, details = _browse_details(db, user, connection_id, project_id)
    db.close()
    with _inspector(details) as insp:
        if not insp.has_schema(schema):
            raise HTTPException(status.HTTP_404_NOT_FOUND, f'Schema "{schema}" not found')
        db_conn = insp.bind
        assert isinstance(db_conn, SAConnection)  # _inspector inspects a connection
        return read_schema_diagram(db_conn, details.db_type, schema)
