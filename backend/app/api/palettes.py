"""Client chart palettes (Part 20 round 2): `/api/palettes` and a project's chart colors
(`/api/projects/{id}/palette`).

Who: Editors and above create / change / delete their project's palettes; admins only for
shared ones (making one shared too). Viewers never list palettes: they get the colors drawn
with in the dashboard (`DashboardOut.palette`) and `GET /api/projects/{id}/palette`.
A project sees only its own palettes and shared ones (client isolation)."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.activity import record
from app.api.auth import CurrentUser
from app.api.projects import project_for, resolve_project
from app.db import get_db
from app.models import ChartPalette, Dashboard, Project, User
from app.palettes.colors import dark_version
from app.palettes.resolve import for_project, usable
from app.palettes.validate import check_palette
from app.permissions import RANK, project_ids, role_in
from app.schemas.palettes import (
    CheckIn,
    CheckOut,
    EffectivePalette,
    PaletteBody,
    PaletteExport,
    PaletteIn,
    PaletteOut,
    ProjectPaletteIn,
    WarningOut,
)

router = APIRouter(prefix="/api/palettes", tags=["palettes"])
project_router = APIRouter(prefix="/api/projects", tags=["palettes"])

DbSession = Annotated[Session, Depends(get_db)]
NOT_FOUND = "Palette not found"
ADMINS_ONLY = "Only admins can change shared palettes."


def _warnings(colors: list[str], dark: list[str]) -> list[WarningOut]:
    return [
        WarningOut(code=w.code, message=w.message, theme=w.theme, colors=w.colors)
        for w in check_palette(colors, dark)
    ]


def _is_editor(db: Session, user: User, project_id: int) -> bool:
    role = role_in(db, user, project_id)
    return role is not None and RANK[role] >= RANK["editor"]


def _can_edit(db: Session, user: User, palette: ChartPalette) -> bool:
    if palette.is_shared:
        return user.is_admin
    return _is_editor(db, user, palette.project_id)


def _out(db: Session, palette: ChartPalette, user: User) -> PaletteOut:
    project = db.get(Project, palette.project_id)
    return PaletteOut(
        id=palette.id,
        project_id=palette.project_id,
        project_name=project.name if project else "",
        name=palette.name,
        colors=list(palette.colors),
        dark_colors=list(palette.dark_colors),
        value_colors=dict(palette.value_colors or {}),
        is_shared=palette.is_shared,
        can_edit=_can_edit(db, user, palette),
        warnings=_warnings(list(palette.colors), list(palette.dark_colors)),
        created_at=palette.created_at,
        updated_at=palette.updated_at,
    )


def _visible(db: Session, user: User, palette: ChartPalette | None) -> ChartPalette:
    """Editors of its project see a palette; everyone sees shared ones. 404 otherwise (as if
    it didn't exist: another client's palettes are never revealed)."""
    if palette is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    if palette.is_shared or _is_editor(db, user, palette.project_id):
        return palette
    raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)


def _editable(db: Session, user: User, palette_id: int) -> ChartPalette:
    palette = _visible(db, user, db.get(ChartPalette, palette_id))
    if not _can_edit(db, user, palette):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            ADMINS_ONLY if palette.is_shared else "You can't change this palette.",
        )
    return palette


def _dark(body: PaletteBody) -> list[str]:
    return (
        body.dark_colors if body.dark_colors is not None else [dark_version(c) for c in body.colors]
    )


def _name_taken(db: Session, project_id: int, name: str, palette_id: int | None = None) -> None:
    stmt = select(ChartPalette.id).where(
        ChartPalette.project_id == project_id, func.lower(ChartPalette.name) == name.lower()
    )
    if palette_id is not None:
        stmt = stmt.where(ChartPalette.id != palette_id)
    if db.scalar(stmt) is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f'A palette named "{name}" already exists.')


def _commit(db: Session, name: str) -> None:
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, f'A palette named "{name}" already exists.'
        ) from exc


def _unshare(db: Session, palette: ChartPalette) -> None:
    """A palette no longer shared: other projects' dashboards and defaults stop using it."""
    db.execute(
        update(Project)
        .where(Project.palette_id == palette.id, Project.id != palette.project_id)
        .values(palette_id=None)
    )
    db.execute(
        update(Dashboard)
        .where(Dashboard.palette_id == palette.id, Dashboard.project_id != palette.project_id)
        .values(palette_id=None)
    )


@router.get("", response_model=list[PaletteOut])
def list_palettes(
    db: DbSession, user: CurrentUser, project_id: Annotated[int | None, Query()] = None
) -> list[PaletteOut]:
    """A project's palettes and the shared ones (Editors). Without a project: every palette
    of the projects the user edits, and the shared ones."""
    if project_id is not None:
        project_for(db, user, project_id, "editor")
        where = or_(ChartPalette.project_id == project_id, ChartPalette.is_shared)
    else:
        ids = project_ids(db, user, "editor")
        where = (
            ChartPalette.id.is_not(None)
            if ids is None
            else or_(ChartPalette.project_id.in_(ids), ChartPalette.is_shared)
        )
    palettes = db.scalars(
        select(ChartPalette).where(where).order_by(func.lower(ChartPalette.name), ChartPalette.id)
    ).all()
    return [_out(db, p, user) for p in palettes]


@router.post("/check", response_model=CheckOut)
def check(payload: CheckIn, user: CurrentUser) -> CheckOut:
    """The warnings of a set of colors (never blocks a save), and their dark versions."""
    dark = payload.dark_colors or [dark_version(c) for c in payload.colors]
    if len(dark) != len(payload.colors):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Give one dark-mode color per color.")
    return CheckOut(dark_colors=dark, warnings=_warnings(payload.colors, dark))


def _create(
    db: Session, user: User, body: PaletteBody, project_id: int, shared: bool
) -> ChartPalette:
    if shared and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can share a palette.")
    _name_taken(db, project_id, body.name)
    palette = ChartPalette(
        project_id=project_id,
        name=body.name,
        colors=body.colors,
        dark_colors=_dark(body),
        value_colors=body.value_colors,
        is_shared=shared,
        created_by=user.id,
    )
    db.add(palette)
    db.flush()
    record(db, user, project_id, "created", "palette", palette.id, palette.name)
    _commit(db, palette.name)
    return palette


@router.post("", response_model=PaletteOut, status_code=status.HTTP_201_CREATED)
def create_palette(payload: PaletteIn, db: DbSession, user: CurrentUser) -> PaletteOut:
    project_id = resolve_project(db, payload.project_id, user=user)
    palette = _create(db, user, payload, project_id, payload.is_shared)
    return _out(db, palette, user)


@router.post("/import", response_model=PaletteOut, status_code=status.HTTP_201_CREATED)
def import_palette(
    payload: PaletteExport,
    db: DbSession,
    user: CurrentUser,
    project_id: Annotated[int | None, Query()] = None,
) -> PaletteOut:
    """A palette from an exported JSON file, into a project (never shared)."""
    target = resolve_project(db, project_id, user=user)
    palette = _create(db, user, payload, target, False)
    return _out(db, palette, user)


@router.get("/{palette_id}", response_model=PaletteOut)
def get_palette(palette_id: int, db: DbSession, user: CurrentUser) -> PaletteOut:
    return _out(db, _visible(db, user, db.get(ChartPalette, palette_id)), user)


@router.get("/{palette_id}/export", response_model=PaletteExport)
def export_palette(palette_id: int, db: DbSession, user: CurrentUser) -> PaletteExport:
    palette = _visible(db, user, db.get(ChartPalette, palette_id))
    return PaletteExport(
        name=palette.name,
        colors=list(palette.colors),
        dark_colors=list(palette.dark_colors),
        value_colors=dict(palette.value_colors or {}),
    )


@router.put("/{palette_id}", response_model=PaletteOut)
def update_palette(
    palette_id: int, payload: PaletteIn, db: DbSession, user: CurrentUser
) -> PaletteOut:
    palette = _editable(db, user, palette_id)
    if payload.is_shared != palette.is_shared and not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can share a palette.")
    _name_taken(db, palette.project_id, payload.name, palette.id)
    was_shared = palette.is_shared
    palette.name = payload.name
    palette.colors = payload.colors
    palette.dark_colors = _dark(payload)
    palette.value_colors = payload.value_colors
    palette.is_shared = payload.is_shared
    if was_shared and not palette.is_shared:
        _unshare(db, palette)
    detail = (
        "shared with every project"
        if palette.is_shared and not was_shared
        else ("no longer shared" if was_shared and not palette.is_shared else None)
    )
    record(db, user, palette.project_id, "changed", "palette", palette.id, palette.name, detail)
    _commit(db, palette.name)
    db.refresh(palette)
    return _out(db, palette, user)


@router.delete("/{palette_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_palette(palette_id: int, db: DbSession, user: CurrentUser) -> Response:
    """Projects and dashboards using it go back to their project's palette / Vita."""
    palette = _editable(db, user, palette_id)
    record(db, user, palette.project_id, "deleted", "palette", palette.id, palette.name)
    db.delete(palette)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---------- a project's chart colors ----------


@project_router.get("/{project_id}/palette", response_model=EffectivePalette)
def project_palette(project_id: int, db: DbSession, user: CurrentUser) -> EffectivePalette:
    """The colors the project's charts are drawn with (Viewers too)."""
    project_for(db, user, project_id, "viewer")
    return for_project(db, project_id)


@project_router.put("/{project_id}/palette", response_model=EffectivePalette)
def set_project_palette(
    project_id: int, payload: ProjectPaletteIn, db: DbSession, user: CurrentUser
) -> EffectivePalette:
    """Project settings > Chart colors: the default palette (Editors; None = Vita)."""
    project = project_for(db, user, project_id, "editor")
    palette = db.get(ChartPalette, payload.palette_id) if payload.palette_id else None
    if payload.palette_id is not None and not usable(palette, project_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    project.palette_id = palette.id if palette else None
    record(
        db,
        user,
        project_id,
        "changed",
        "project",
        project.id,
        project.name,
        f"chart colors: {palette.name if palette else 'Vita'}",
    )
    db.commit()
    return for_project(db, project_id)
