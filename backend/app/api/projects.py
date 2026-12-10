"""Projects (/api/projects): each one owns its connections, uploads, datasets, saved queries,
charts and dashboards. Other routers use `resolve_project` to place new items and to keep
references inside one project (a chart only uses its project's datasets, a dashboard only
its project's charts)."""

import json
import logging
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.activity import record
from app.api.auth import require_user
from app.db import get_db
from app.models import (
    ActivityEntry,
    Chart,
    Connection,
    Dashboard,
    Dataset,
    Project,
    ProjectMember,
    SavedQuery,
    Upload,
    User,
)
from app.permissions import Role, project_ids, require_role, role_in
from app.schemas.projects import (
    ActivityOut,
    CandidateOut,
    MemberIn,
    MemberOut,
    ProjectDashboard,
    ProjectIn,
    ProjectOut,
    SetupDraftIn,
)
from app.settings_store import can_create_projects
from app.uploads.bootstrap import drop_project_space
from app.uploads.datasets import is_upload_dataset

log = logging.getLogger(__name__)

router = APIRouter()

DbSession = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(require_user)]

DEFAULT_PROJECT = "My workspace"


# ---------- helpers used by the other routers ----------


def project_or_404(db: Session, project_id: int) -> Project:
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Project not found")
    return project


def project_for(db: Session, user: User, project_id: int, need: Role) -> Project:
    """The project if the user has at least `need` in it (404 / 403 otherwise)."""
    project = project_or_404(db, project_id)
    require_role(db, user, project_id, need, "Project not found")
    return project


def add_owner(db: Session, project: Project, user: User) -> None:
    """The creator of a project is its Owner (admins too, so it shows as theirs)."""
    db.add(ProjectMember(project_id=project.id, user_id=user.id, role="owner"))


def default_project_id(db: Session, user: User, need: Role = "editor") -> int:
    """The project used when a request names none (API clients from before projects):
    the oldest one the user may use, or a new "My workspace" when there is none at all."""
    allowed = project_ids(db, user, need)
    stmt = select(Project.id).order_by(Project.id).limit(1)
    if allowed is not None:
        stmt = stmt.where(Project.id.in_(allowed))
    found = db.scalar(stmt)
    if found is not None:
        return found
    if allowed is not None and db.scalar(select(Project.id).limit(1)) is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pick a project you can edit.")
    project = Project(name=DEFAULT_PROJECT)
    db.add(project)
    db.flush()
    add_owner(db, project, user)
    db.flush()
    return project.id


def resolve_project(
    db: Session,
    project_id: int | None,
    owner: int | None = None,
    what: str = "",
    *,
    user: User,
    need: Role = "editor",
) -> int:
    """The project a new / changed item goes in, after checking the user has at least `need`
    there. `owner` is the project of what it uses (a chart's dataset...): it must be the
    same, and it is the default when none is named."""
    if project_id is not None:
        project_for(db, user, project_id, need)
        if owner is not None and owner != project_id:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{what} belongs to another project.")
        return project_id
    if owner is not None:
        require_role(db, user, owner, need, "Project not found")
        return owner
    return default_project_id(db, user, need)


def same_project(owner: int | None, project_id: int, what: str) -> None:
    """`owner` None = shared by every project (the built-in Uploads connection)."""
    if owner is not None and owner != project_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"{what} belongs to another project.")


# ---------- API ----------


def _out(db: Session, project: Project, user: User) -> ProjectOut:
    def count(model: type[Dashboard | Dataset | Chart | SavedQuery | Connection]) -> int:
        return db.scalar(select(func.count()).where(model.project_id == project.id)) or 0

    datasets = list(
        db.scalars(
            select(Dataset)
            .where(Dataset.project_id == project.id)
            .options(selectinload(Dataset.connection))
        )
    )
    sources: list[Literal["database", "file"]] = []
    if count(Connection):
        sources.append("database")
    if any(is_upload_dataset(d) for d in datasets):
        sources.append("file")
    dashboards = db.scalars(
        select(Dashboard)
        .where(Dashboard.project_id == project.id)
        .order_by(Dashboard.updated_at.desc(), Dashboard.id.desc())
        .limit(3)
    )
    return ProjectOut(
        id=project.id,
        name=project.name,
        description=project.description,
        dashboard_count=count(Dashboard),
        dataset_count=len(datasets),
        chart_count=count(Chart),
        connection_count=count(Connection),
        saved_query_count=count(SavedQuery),
        sources=sources,
        dashboards=[
            ProjectDashboard(
                id=d.id,
                name=d.name,
                chart_count=sum(1 for t in d.layout if t.get("type") == "chart"),
            )
            for d in dashboards
        ],
        setup_draft=project.setup_draft,
        role=role_in(db, user, project.id) or "viewer",
        created_at=project.created_at,
        updated_at=project.updated_at,
    )


def _name_taken(name: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "A project with that name already exists.")


def _check_name_free(db: Session, name: str, project_id: int | None = None) -> None:
    stmt = select(Project.id).where(func.lower(Project.name) == name.lower())
    if project_id is not None:
        stmt = stmt.where(Project.id != project_id)
    if db.scalar(stmt) is not None:
        raise _name_taken(name)


def _commit(db: Session, name: str) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _name_taken(name) from None


@router.get("", response_model=list[ProjectOut])
def list_projects(db: DbSession, user: CurrentUser) -> list[ProjectOut]:
    """The user's projects (an admin sees every project)."""
    stmt = select(Project).order_by(Project.created_at, Project.id)
    allowed = project_ids(db, user)
    if allowed is not None:
        stmt = stmt.where(Project.id.in_(allowed))
    return [_out(db, p, user) for p in db.scalars(stmt)]


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(payload: ProjectIn, db: DbSession, user: CurrentUser) -> ProjectOut:
    if not can_create_projects(db, user.is_admin):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can create projects.")
    name = payload.name.strip()
    if not name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give the project a name.")
    _check_name_free(db, name)
    project = Project(name=name, description=(payload.description or "").strip() or None)
    db.add(project)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise _name_taken(name) from None
    add_owner(db, project, user)
    _commit(db, name)
    record(db, user, project.id, "created", "project", project.id, project.name)
    db.commit()
    db.refresh(project)
    return _out(db, project, user)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: int, db: DbSession, user: CurrentUser) -> ProjectOut:
    return _out(db, project_for(db, user, project_id, "viewer"), user)


@router.put("/{project_id}", response_model=ProjectOut)
def update_project(
    project_id: int, payload: ProjectIn, db: DbSession, user: CurrentUser
) -> ProjectOut:
    project = project_for(db, user, project_id, "owner")
    name = payload.name.strip()
    if not name:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give the project a name.")
    _check_name_free(db, name, project_id)
    detail = f"renamed from {project.name}" if project.name != name else None
    project.name = name
    record(db, user, project.id, "changed", "project", project.id, name, detail)
    project.description = (payload.description or "").strip() or None
    _commit(db, name)
    db.refresh(project)
    return _out(db, project, user)


# Way more than a draft needs (it holds choices and a query, not data).
MAX_DRAFT_BYTES = 200_000


@router.put("/{project_id}/setup-draft", response_model=ProjectOut)
def save_setup_draft(
    project_id: int, payload: SetupDraftIn, db: DbSession, user: CurrentUser
) -> ProjectOut:
    """Keep the unfinished setup wizard, to resume it later."""
    project = project_for(db, user, project_id, "editor")
    if len(json.dumps(payload.draft)) > MAX_DRAFT_BYTES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The setup draft is too big.")
    project.setup_draft = payload.draft
    db.commit()
    db.refresh(project)
    return _out(db, project, user)


@router.delete("/{project_id}/setup-draft", status_code=status.HTTP_204_NO_CONTENT)
def clear_setup_draft(project_id: int, db: DbSession, user: CurrentUser) -> Response:
    project = project_for(db, user, project_id, "editor")
    project.setup_draft = None
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: int,
    db: DbSession,
    user: CurrentUser,
    confirm: Annotated[str, Query(max_length=100)] = "",
) -> Response:
    """Deletes the project and everything in it: dashboards, charts, datasets, saved queries,
    connections, uploads, and the tables its uploaded files became. `confirm` must be the
    project's name (typed by the user)."""
    project = project_for(db, user, project_id, "owner")
    if confirm.strip() != project.name:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Type the project's name exactly to delete it."
        )
    datasets = list(
        db.scalars(
            select(Dataset)
            .where(Dataset.project_id == project_id)
            .options(selectinload(Dataset.connection))
        )
    )
    mine = {d.id for d in datasets}
    # Its uploaded tables live in its own schema (Part 18): dropped with it.
    has_uploads = (
        any(is_upload_dataset(d) for d in datasets)
        or db.scalar(select(Upload.id).where(Upload.project_id == project_id).limit(1)) is not None
    )

    db.execute(delete(Dashboard).where(Dashboard.project_id == project_id))
    db.execute(delete(Chart).where(Chart.project_id == project_id))
    db.execute(update(Upload).where(Upload.dataset_id.in_(mine)).values(dataset_id=None))
    db.execute(delete(Upload).where(Upload.project_id == project_id))
    for dataset in datasets:
        db.delete(dataset)  # columns and metrics with it
    db.flush()
    db.execute(delete(SavedQuery).where(SavedQuery.project_id == project_id))
    # Datasets of other projects can't use these connections (same-project rule).
    db.execute(delete(Connection).where(Connection.project_id == project_id))
    db.delete(project)
    db.commit()
    if has_uploads:
        # After the commit: a schema that can't be dropped is only wasted space.
        try:
            drop_project_space(project_id)
        except psycopg.Error:
            log.warning("Couldn't drop the uploads of project %s", project_id, exc_info=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- members (Part 18) ----------


def _who(person: User) -> str:
    return person.name or person.email or person.username


def _members(db: Session, project_id: int) -> list[MemberOut]:
    rows = db.execute(
        select(ProjectMember.role, User)
        .join(User, User.id == ProjectMember.user_id)
        .where(ProjectMember.project_id == project_id)
        .order_by(func.lower(User.name), User.id)
    ).all()
    return [
        MemberOut(
            user_id=u.id,
            name=u.name or u.username,
            email=u.email,
            username=u.username,
            role=role,
            is_disabled=u.is_disabled,
        )
        for role, u in rows
    ]


def _owner_count(db: Session, project_id: int) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(ProjectMember)
            .join(User, User.id == ProjectMember.user_id)
            .where(
                ProjectMember.project_id == project_id,
                ProjectMember.role == "owner",
                User.is_disabled.is_(False),
            )
        )
        or 0
    )


def _keep_an_owner(db: Session, project_id: int, member: ProjectMember | None) -> None:
    """A project always keeps at least one active Owner."""
    if member is not None and member.role == "owner" and _owner_count(db, project_id) <= 1:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "A project needs at least one Owner. Make someone else an Owner first.",
        )


@router.get("/{project_id}/members", response_model=list[MemberOut])
def list_members(project_id: int, db: DbSession, user: CurrentUser) -> list[MemberOut]:
    project_for(db, user, project_id, "viewer")
    return _members(db, project_id)


@router.get("/{project_id}/members/candidates", response_model=list[CandidateOut])
def member_candidates(project_id: int, db: DbSession, user: CurrentUser) -> list[CandidateOut]:
    """Active users who aren't members yet (an Owner picks one in the Members panel)."""
    project_for(db, user, project_id, "owner")
    members = select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)
    users = db.scalars(
        select(User)
        .where(User.is_disabled.is_(False), User.id.not_in(members))
        .order_by(func.lower(User.name), User.id)
    )
    return [
        CandidateOut(user_id=u.id, name=u.name or u.username, email=u.email, username=u.username)
        for u in users
    ]


@router.put("/{project_id}/members/{user_id}", response_model=list[MemberOut])
def set_member(
    project_id: int, user_id: int, payload: MemberIn, db: DbSession, user: CurrentUser
) -> list[MemberOut]:
    """Add a person with a role, or change their role."""
    project_for(db, user, project_id, "owner")
    person = db.get(User, user_id)
    if person is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    member = db.get(ProjectMember, (project_id, user_id))
    if member is None:
        if person.is_disabled:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This user is disabled.")
        db.add(ProjectMember(project_id=project_id, user_id=user_id, role=payload.role))
        record(db, user, project_id, "created", "member", person.id, _who(person), payload.role)
    elif member.role != payload.role:
        if payload.role != "owner":
            _keep_an_owner(db, project_id, member)
        member.role = payload.role
        record(db, user, project_id, "changed", "member", person.id, _who(person), payload.role)
    db.commit()
    return _members(db, project_id)


@router.delete("/{project_id}/members/{user_id}", response_model=list[MemberOut])
def remove_member(
    project_id: int, user_id: int, db: DbSession, user: CurrentUser
) -> list[MemberOut]:
    project_for(db, user, project_id, "owner")
    member = db.get(ProjectMember, (project_id, user_id))
    if member is not None:
        _keep_an_owner(db, project_id, member)
        person = db.get(User, user_id)
        name = _who(person) if person else f"user {user_id}"
        record(db, user, project_id, "deleted", "member", user_id, name, member.role)
        db.delete(member)
        db.commit()
    return _members(db, project_id)


# ---------- activity log (Part 18 round 2) ----------


@router.get("/{project_id}/activity", response_model=list[ActivityOut])
def project_activity(
    project_id: int,
    db: DbSession,
    user: CurrentUser,
    before: int | None = None,
    limit: int = Query(default=50, ge=1, le=200),
) -> list[ActivityEntry]:
    """Newest first; `before` = the last id already shown (Load more). Owners and admins."""
    project_for(db, user, project_id, "owner")
    stmt = select(ActivityEntry).where(ActivityEntry.project_id == project_id)
    if before is not None:
        stmt = stmt.where(ActivityEntry.id < before)
    return list(db.scalars(stmt.order_by(ActivityEntry.id.desc()).limit(limit)))
