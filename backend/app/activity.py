"""The activity log of a project (Part 18 round 2): who created, changed or deleted what,
and when. Owners and admins read it (`GET /api/projects/{id}/activity`).

`record` adds an entry to the session: it is committed with the change itself, so a change
that fails leaves no entry. Names are copied in: the log still reads right after a rename,
a deleted item or a deleted user.
"""

from typing import Literal

from sqlalchemy.orm import Session

from app.models import ActivityEntry, User

Action = Literal[
    "created", "changed", "deleted", "shared", "revoked", "uploaded", "sent", "paused", "resumed"
]
ObjectType = Literal[
    "project",
    "member",
    "connection",
    "saved_query",
    "dataset",
    "chart",
    "dashboard",
    "share",
    "schedule",
    "palette",
]


def record(
    db: Session,
    user: User | None,
    project_id: int | None,
    action: Action,
    object_type: ObjectType,
    object_id: int | None,
    object_name: str,
    detail: str | None = None,
) -> None:
    if project_id is None:  # the built-in Uploads connection belongs to no project
        return
    db.add(
        ActivityEntry(
            project_id=project_id,
            user_id=user.id if user else None,
            user_name=(user.name or user.username) if user else "Vita",
            action=action,
            object_type=object_type,
            object_id=object_id,
            object_name=object_name[:255],
            detail=detail[:500] if detail else None,
        )
    )
