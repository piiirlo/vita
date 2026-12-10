"""Who may do what (Part 18). Fixed roles, nothing to configure.

- An **Admin** manages users and acts as an Owner in every project.
- In a project a user is a **Viewer** (dashboards, filters, CSV), an **Editor** (queries,
  datasets, charts, dashboards; uses the project's connections) or an **Owner** (Editor +
  members, connections, deleting the project).

Every endpoint checks with `require_role` (or the list filters `project_ids`) on the
project of what it touches. A user who isn't a member gets a 404, as if the item didn't
exist; a member whose role is too low gets a 403.

The built-in Uploads connection belongs to no project: an Editor of any project may use
it. Every query on it runs as one project's own database role, which can only read that
project's schema (app/uploads/bootstrap.py), so the database keeps projects apart.
"""

from typing import Literal

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Connection, ProjectMember, User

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
    can be used by an editor of any project (as that project's role)."""
    if conn.project_id is not None:
        require_role(db, user, conn.project_id, need, "Connection not found")
        return
    if user.is_admin:
        return
    if need == "owner":
        raise HTTPException(status.HTTP_403_FORBIDDEN, NOT_ALLOWED)
    if not project_ids(db, user, "editor"):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Connection not found")
