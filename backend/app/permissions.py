"""Who may do what (Part 18). Fixed roles, nothing to configure.

- An **Admin** manages users and acts as an Owner in every project.
- In a project a user is a **Viewer** (dashboards, filters, CSV), an **Editor** (queries,
  datasets, charts, dashboards; uses the project's connections) or an **Owner** (Editor +
  members, connections, deleting the project).

Every endpoint checks with `require_role` (or the list filters `project_ids`) on the
project of what it touches. A user who isn't a member gets a 404, as if the item didn't
exist; a member whose role is too low gets a 403.

The built-in Uploads connection belongs to no project: an Editor of any project may use
it, but only for the uploaded tables of the projects they edit (`check_uploads_sql`,
`check_uploads_table`), so one project can't read another's files.
"""

import re
from typing import Literal

import sqlglot
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError

from app.models import Connection, Dataset, ProjectMember, Upload, User

Role = Literal["viewer", "editor", "owner"]
ROLES: tuple[Role, ...] = ("viewer", "editor", "owner")
RANK: dict[str, int] = {"viewer": 1, "editor": 2, "owner": 3}

NOT_FOUND = "Not found"
NOT_ALLOWED = "Your role in this project doesn't allow this."


def role_in(db: Session, user: User, project_id: int) -> Role | None:
    """The user's role in the project (an admin is an owner everywhere), None = no access."""
    if user.is_admin:
        return "owner"
    role = db.scalar(
        select(ProjectMember.role).where(
            ProjectMember.project_id == project_id, ProjectMember.user_id == user.id
        )
    )
    return role if role in RANK else None  # type: ignore[return-value]


def has_role(db: Session, user: User, project_id: int, need: Role) -> bool:
    role = role_in(db, user, project_id)
    return role is not None and RANK[role] >= RANK[need]


def require_role(
    db: Session, user: User, project_id: int, need: Role, not_found: str = NOT_FOUND
) -> Role:
    """The user's role, or 404 (not a member) / 403 (role too low)."""
    role = role_in(db, user, project_id)
    if role is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, not_found)
    if RANK[role] < RANK[need]:
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED)
    return role


def project_ids(db: Session, user: User, need: Role = "viewer") -> set[int] | None:
    """The projects where the user has at least `need`; None = every project (an admin)."""
    if user.is_admin:
        return None
    allowed = [r for r in ROLES if RANK[r] >= RANK[need]]
    return set(
        db.scalars(
            select(ProjectMember.project_id).where(
                ProjectMember.user_id == user.id, ProjectMember.role.in_(allowed)
            )
        )
    )


def require_admin(user: User) -> None:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can do this.")


# ---------- connections ----------


def require_connection(db: Session, user: User, conn: Connection, need: Role = "editor") -> None:
    """Use a connection (`editor`) or change it (`owner`). The built-in Uploads connection
    can be used by an editor of any project (only for its own tables, see below)."""
    if conn.project_id is not None:
        require_role(db, user, conn.project_id, need, "Connection not found")
        return
    if user.is_admin:
        return
    if need == "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED)
    if not project_ids(db, user, "editor"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found")


def uploads_tables(db: Session, user: User) -> set[str] | None:
    """Uploaded tables (lowercase names) the user may read on the Uploads connection: those
    of the projects they edit. None = all (an admin)."""
    projects = project_ids(db, user, "editor")
    if projects is None:
        return None
    if not projects:
        return set()
    from_uploads = db.scalars(
        select(Upload.table_name).where(
            Upload.project_id.in_(projects), Upload.table_name.is_not(None)
        )
    )
    from_datasets = db.scalars(
        select(Dataset.table_name)
        .join(Connection, Connection.id == Dataset.connection_id)
        .where(
            Dataset.project_id.in_(projects),
            Connection.builtin.is_not(None),
            Dataset.kind == "table",
            Dataset.table_name.is_not(None),
        )
    )
    return {t.lower() for t in [*from_uploads, *from_datasets] if t}


# Postgres functions that run SQL given as text, or read a table by name: they would get
# around the table check.
_DYNAMIC_SQL = re.compile(
    r"(^|_)(to_xml|to_xmlschema|to_xml_and_xmlschema)$|^ts_stat$|^dblink|^pg_|^lo_"
    r"|^query_to|^cursor_to|^table_to|^schema_to|^database_to|^xpath|^current_setting$",
    re.IGNORECASE,
)


def _forbidden() -> HTTPException:
    return HTTPException(
        status.HTTP_403_FORBIDDEN,
        "On the Uploads database you can only read the files uploaded to your projects.",
    )


def check_uploads_table(db: Session, user: User, conn: Connection, table: str | None) -> None:
    if conn.builtin is None:
        return
    allowed = uploads_tables(db, user)
    if allowed is not None and (table or "").lower() not in allowed:
        raise _forbidden()


def check_uploads_sql(db: Session, user: User, conn: Connection, sql: str) -> None:
    """SQL on the Uploads connection may only name the user's own uploaded tables (in the
    `uploads` schema or unqualified) and no function that runs SQL from text."""
    if conn.builtin is None:
        return
    allowed = uploads_tables(db, user)
    if allowed is None:
        return
    try:
        statements = sqlglot.parse(sql, read="postgres")
    except (ParseError, TokenError):
        return  # the query engine reports the syntax error itself
    for statement in statements:
        if statement is None:
            continue
        ctes = {c.alias_or_name.lower() for c in statement.find_all(exp.CTE)}
        for table in statement.find_all(exp.Table):
            name = table.name.lower()
            if not name:
                raise _forbidden()  # a table function or a subquery as a table
            if not table.db and name in ctes:
                continue
            if table.catalog or (table.db and table.db.lower() != "uploads"):
                raise _forbidden()
            if name not in allowed:
                raise _forbidden()
        for func in statement.find_all(exp.Func):
            name = func.name if isinstance(func, exp.Anonymous) else func.sql_name()
            if _DYNAMIC_SQL.search(name or ""):
                raise _forbidden()
