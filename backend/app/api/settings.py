"""Admin settings (Part 18 round 2): `/api/settings`. Every user may read them (the UI hides
"New project" and the public-link option); only admins change them."""

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.auth import CurrentUser
from app.api.users import DbSession
from app.permissions import require_admin
from app.settings_store import ProjectCreation, all_settings, set_setting

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsOut(BaseModel):
    project_creation: ProjectCreation
    public_links: bool


class SettingsIn(BaseModel):
    """Only the fields given change."""

    project_creation: ProjectCreation | None = None
    public_links: bool | None = None


@router.get("", response_model=SettingsOut)
def get_settings(db: DbSession, user: CurrentUser) -> SettingsOut:
    return SettingsOut(**all_settings(db))


@router.put("", response_model=SettingsOut)
def update_settings(payload: SettingsIn, db: DbSession, user: CurrentUser) -> SettingsOut:
    require_admin(user)
    for key, value in payload.model_dump(exclude_none=True).items():
        set_setting(db, key, value)
    db.commit()
    return SettingsOut(**all_settings(db))
