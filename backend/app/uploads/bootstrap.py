"""The built-in Uploads database: created on the metadata Postgres server at startup.

- database `vita_uploads` (VITA_UPLOADS_DB). Each project has its own schema
  `project_<id>` and its own role `<db>_p<id>` (Part 18): CONNECT, USAGE and SELECT on that
  schema only, read-only by default, its search_path = its schema. The built-in "Uploads"
  connection runs a project's queries as that project's role (`project_details`), so the
  database itself keeps one project from reading another's files. Spaces are created
  lazily (`ensure_project_space`) and dropped with the project.
- schema `uploads`: where every table lived before Part 18. Startup moves them into their
  project's schema (`migrate_shared_tables`); it stays, empty.
- role `<db>_reader`: CONNECT only (no SELECT anywhere since Part 18). The connection's
  stored credentials, used when no project is given: it can connect and read nothing.
- role `<db>_writer`: CONNECT + CREATE in the project schemas (it owns the tables it
  creates, so it can replace them and insert into them). Only the upload service uses it,
  never run_query.
- neither role can connect to the metadata database (PUBLIC loses CONNECT on it).

Passwords are derived from VITA_SECRET_KEY (HMAC) and set again on every start: nothing new
to configure, and changing the key rotates them. Idempotent, and serialized with an
advisory lock so several workers can start at once.
"""

import hashlib
import hmac
import logging
import re
from dataclasses import dataclass

import psycopg
from psycopg import sql
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.crypto import encrypt_password
from app.engines import ConnectionDetails
from app.models import Connection, Dataset, SavedQuery, Upload

log = logging.getLogger(__name__)

SCHEMA = "uploads"
CONNECTION_NAME = "Uploads"
BUILTIN = "uploads"
_LOCK_ID = 7_301_012
PROJECT_PREFIX = "project_"


def project_schema(project_id: int) -> str:
    return f"{PROJECT_PREFIX}{project_id}"


def project_role(project_id: int, s: "UploadsServer | None" = None) -> str:
    return f"{(s or server()).database}_p{project_id}"


@dataclass(frozen=True)
class UploadsServer:
    host: str
    port: int
    database: str
    reader: str
    writer: str

    def password(self, role: str) -> str:
        return derived_password(role)


def derived_password(role: str) -> str:
    key = settings.vita_secret_key.encode()
    return hmac.new(key, f"vita-uploads:{role}".encode(), hashlib.sha256).hexdigest()


def server() -> UploadsServer:
    url = make_url(settings.database_url)
    db = settings.vita_uploads_db
    return UploadsServer(
        host=url.host or "localhost",
        port=url.port or 5432,
        database=db,
        reader=f"{db}_reader",
        writer=f"{db}_writer",
    )


def _admin_conninfo(database: str) -> str:
    url = make_url(settings.database_url)
    return psycopg.conninfo.make_conninfo(
        host=url.host or "localhost",
        port=url.port or 5432,
        dbname=database,
        user=url.username or "",
        password=url.password or "",
        connect_timeout=5,
    )


def ensure_database() -> UploadsServer:
    """Create (or fix up) the Uploads database, schema and roles. Raises on failure."""
    s = server()
    meta_db = make_url(settings.database_url).database or "postgres"
    with psycopg.connect(_admin_conninfo(meta_db), autocommit=True) as admin:
        admin.execute("SELECT pg_advisory_lock(%s)", (_LOCK_ID,))
        try:
            exists = admin.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (s.database,)
            ).fetchone()
            if not exists:
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(s.database)))
            for role in (s.reader, s.writer):
                if not admin.execute(
                    "SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)
                ).fetchone():
                    admin.execute(sql.SQL("CREATE ROLE {} LOGIN").format(sql.Identifier(role)))
                admin.execute(
                    sql.SQL(
                        "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                        "NOREPLICATION NOBYPASSRLS PASSWORD {}"
                    ).format(sql.Identifier(role), sql.Literal(s.password(role)))
                )
            # The reader is read-only by default, on top of SELECT-only grants and
            # run_query's read-only transaction.
            admin.execute(
                sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(
                    sql.Identifier(s.reader)
                )
            )
            uploads_db = sql.Identifier(s.database)
            admin.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(uploads_db))
            admin.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}, {}").format(
                    uploads_db, sql.Identifier(s.reader), sql.Identifier(s.writer)
                )
            )
            # Neither upload role can open the metadata database.
            admin.execute(
                sql.SQL("REVOKE CONNECT, TEMPORARY ON DATABASE {} FROM PUBLIC").format(
                    sql.Identifier(meta_db)
                )
            )
        finally:
            admin.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_ID,))

    with psycopg.connect(_admin_conninfo(s.database), autocommit=True) as admin:
        schema, reader, writer = (
            sql.Identifier(SCHEMA),
            sql.Identifier(s.reader),
            sql.Identifier(s.writer),
        )
        admin.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(schema))
        admin.execute(sql.SQL("REVOKE ALL ON SCHEMA public FROM PUBLIC"))
        admin.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(schema))
        admin.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA {} TO {}").format(schema, writer))
        # Part 18: the shared reader reads nothing; each project has its own role.
        admin.execute(
            sql.SQL("REVOKE SELECT ON ALL TABLES IN SCHEMA {} FROM {}").format(schema, reader)
        )
        admin.execute(
            sql.SQL(
                "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} REVOKE SELECT ON TABLES FROM {}"
            ).format(writer, schema, reader)
        )
        # Tables restored from a backup (pg_restore --no-owner) belong to the admin: give them
        # back to the writer (replace / append / delete need it). Their project's role gets
        # SELECT again below.
        for table_schema, table in admin.execute(
            "SELECT schemaname, tablename FROM pg_tables "
            "WHERE (schemaname = %s OR schemaname LIKE %s) AND tableowner <> %s",
            (SCHEMA, PROJECT_PREFIX.replace("_", "\\_") + "%", s.writer),
        ).fetchall():
            admin.execute(
                sql.SQL("ALTER TABLE {} OWNER TO {}").format(
                    sql.Identifier(table_schema, table), writer
                )
            )
        projects = [
            int(name[len(PROJECT_PREFIX) :])
            for (name,) in admin.execute("SELECT nspname FROM pg_namespace").fetchall()
            if re.fullmatch(rf"{PROJECT_PREFIX}\d+", name)
        ]
        # The writer's search path is the uploads schema (the importer always names a project
        # schema); it can't create anywhere it wasn't granted.
        admin.execute(sql.SQL("ALTER ROLE {} SET search_path = {}").format(writer, schema))
    # Each project's role and grants again (new password after a key change, restored tables).
    _ready.clear()
    for project_id in projects:
        ensure_project_space(project_id)
    return s


# ---------- one space per project (Part 18) ----------

# (database, project) pairs set up by this process: queries don't pay for DDL every time.
_ready: set[tuple[str, int]] = set()


def ensure_project_space(project_id: int) -> None:
    """The project's schema and its role (read-only, only that schema). Idempotent."""
    s = server()
    if (s.database, project_id) in _ready:
        return
    role, schema = (
        sql.Identifier(project_role(project_id, s)),
        sql.Identifier(project_schema(project_id)),
    )
    with psycopg.connect(_admin_conninfo(s.database), autocommit=True) as admin:
        admin.execute("SELECT pg_advisory_lock(%s)", (_LOCK_ID,))
        try:
            name = project_role(project_id, s)
            if not admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone():
                admin.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
            admin.execute(
                sql.SQL(
                    "ALTER ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE "
                    "NOREPLICATION NOBYPASSRLS PASSWORD {}"
                ).format(role, sql.Literal(derived_password(name)))
            )
            admin.execute(
                sql.SQL("ALTER ROLE {} SET default_transaction_read_only = on").format(role)
            )
            admin.execute(sql.SQL("ALTER ROLE {} SET search_path = {}").format(role, schema))
            admin.execute(
                sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(
                    sql.Identifier(s.database), role
                )
            )
            admin.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(schema))
            admin.execute(sql.SQL("REVOKE ALL ON SCHEMA {} FROM PUBLIC").format(schema))
            writer = sql.Identifier(s.writer)
            admin.execute(sql.SQL("GRANT USAGE, CREATE ON SCHEMA {} TO {}").format(schema, writer))
            admin.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO {}").format(schema, role))
            admin.execute(
                sql.SQL(
                    "ALTER DEFAULT PRIVILEGES FOR ROLE {} IN SCHEMA {} GRANT SELECT ON TABLES TO {}"
                ).format(writer, schema, role)
            )
            admin.execute(
                sql.SQL("GRANT SELECT ON ALL TABLES IN SCHEMA {} TO {}").format(schema, role)
            )
        finally:
            admin.execute("SELECT pg_advisory_unlock(%s)", (_LOCK_ID,))
    _ready.add((s.database, project_id))


def project_details(project_id: int) -> ConnectionDetails:
    """How the Uploads connection connects for one project: as the project's own role."""
    ensure_project_space(project_id)
    s = server()
    role = project_role(project_id, s)
    return ConnectionDetails(
        db_type="postgresql",
        host=s.host,
        port=s.port,
        database=s.database,
        username=role,
        password=derived_password(role),
    )


def drop_project_space(project_id: int) -> None:
    """A deleted project: its schema (every uploaded table in it) and its role. Raises
    psycopg.Error."""
    s = server()
    name = project_role(project_id, s)
    with psycopg.connect(_admin_conninfo(s.database), autocommit=True) as admin:
        admin.execute(
            sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(
                sql.Identifier(project_schema(project_id))
            )
        )
        if admin.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (name,)).fetchone():
            admin.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(name)))
            admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(name)))
    _ready.discard((s.database, project_id))


# ---------- moving the tables of before Part 18 ----------

_QUALIFIER = re.compile(r'(?<![\w$."])(?:uploads|"uploads")(\s*\.)', re.IGNORECASE)


def qualify_for_project(text: str, project_id: int) -> str:
    """SQL that named `uploads.<table>` now names the project's schema."""
    return _QUALIFIER.sub(lambda m: project_schema(project_id) + m.group(1), text)


def migrate_shared_tables(session: Session, s: UploadsServer, conn: Connection) -> None:
    """Move each table of the shared `uploads` schema into the schema of the project that
    uses it (copies for any other project using it too), then point datasets, uploads and
    saved queries there. Idempotent: what was moved isn't in `uploads` anymore, and the
    metadata step only changes what still says `uploads`."""
    datasets = list(session.scalars(select(Dataset).where(Dataset.connection_id == conn.id)))
    uploads = list(session.scalars(select(Upload).where(Upload.table_schema == SCHEMA)))
    with psycopg.connect(_admin_conninfo(s.database), autocommit=True) as admin:
        tables = [
            t
            for (t,) in admin.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = %s", (SCHEMA,)
            ).fetchall()
        ]
        for table in tables:
            word = re.compile(rf"(?<![\w$]){re.escape(table)}(?![\w$])", re.IGNORECASE)
            users = sorted(
                {
                    d.project_id
                    for d in datasets
                    if (d.kind == "table" and d.schema == SCHEMA and d.table_name == table)
                    or (d.kind == "sql" and d.sql and word.search(d.sql))
                }
                | {u.project_id for u in uploads if u.table_name == table}
            )
            if not users:
                log.warning("Uploaded table %s isn't used by any project; left in place", table)
                continue
            for project_id in users:
                ensure_project_space(project_id)
            first = sql.Identifier(project_schema(users[0]), table)
            admin.execute(
                sql.SQL("ALTER TABLE {} SET SCHEMA {}").format(
                    sql.Identifier(SCHEMA, table), sql.Identifier(project_schema(users[0]))
                )
            )
            for project_id in users[1:]:
                copy = sql.Identifier(project_schema(project_id), table)
                admin.execute(sql.SQL("CREATE TABLE {} AS TABLE {}").format(copy, first))
                admin.execute(
                    sql.SQL("ALTER TABLE {} OWNER TO {}").format(copy, sql.Identifier(s.writer))
                )
            for project_id in users:
                admin.execute(
                    sql.SQL("GRANT SELECT ON {} TO {}").format(
                        sql.Identifier(project_schema(project_id), table),
                        sql.Identifier(project_role(project_id, s)),
                    )
                )
            log.info("Moved uploaded table %s into project(s) %s", table, users)

    changed = False
    for d in datasets:
        if d.kind == "table" and d.schema == SCHEMA:
            d.schema, changed = project_schema(d.project_id), True
        elif d.kind == "sql" and d.sql and qualify_for_project(d.sql, d.project_id) != d.sql:
            d.sql, changed = qualify_for_project(d.sql, d.project_id), True
    for u in uploads:
        u.table_schema, changed = project_schema(u.project_id), True
    for q in session.scalars(select(SavedQuery).where(SavedQuery.connection_id == conn.id)):
        if qualify_for_project(q.sql, q.project_id) != q.sql:
            q.sql, changed = qualify_for_project(q.sql, q.project_id), True
    if changed:
        conn.updated_at = func.now()  # no chart is served a cached result of before
        session.commit()


def ensure_connection(session: Session, s: UploadsServer) -> Connection:
    """The built-in "Uploads" connection (reader role); created or brought up to date."""
    conn = session.scalar(select(Connection).where(Connection.builtin == BUILTIN))
    if conn is None:
        taken = session.scalar(select(Connection).where(Connection.name == CONNECTION_NAME))
        conn = Connection(
            name=CONNECTION_NAME if taken is None else f"{CONNECTION_NAME} (built-in)",
            db_type="postgresql",
            builtin=BUILTIN,
        )
        session.add(conn)
    conn.host = s.host
    conn.port = s.port
    conn.database = s.database
    conn.username = s.reader
    conn.password_encrypted = encrypt_password(s.password(s.reader))
    conn.extra = None
    session.commit()
    session.refresh(conn)
    return conn


def ensure_uploads(session_factory: sessionmaker[Session]) -> Connection | None:
    """Startup: the database, roles and connection. Logged, not raised: Vita still starts
    (uploads then answer with the reason)."""
    try:
        s = ensure_database()
        with session_factory() as session:
            conn = ensure_connection(session, s)
            # Part 18: tables of the shared schema go to their project's own schema.
            migrate_shared_tables(session, s, conn)
            return conn
    except Exception:
        log.exception("Couldn't set up the Uploads database; file uploads won't work")
        return None


def writer_conninfo(s: UploadsServer | None = None) -> str:
    s = s or server()
    return psycopg.conninfo.make_conninfo(
        host=s.host,
        port=s.port,
        dbname=s.database,
        user=s.writer,
        password=s.password(s.writer),
        connect_timeout=5,
    )


def admin_details() -> ConnectionDetails:
    """The server's admin on the Uploads database: only to stop a project role's query
    (pg_cancel_backend needs the same role or more)."""
    url = make_url(settings.database_url)
    return ConnectionDetails(
        db_type="postgresql",
        host=url.host or "localhost",
        port=url.port or 5432,
        database=server().database,
        username=url.username or "",
        password=url.password or None,
    )
