"""Admin settings (Part 18 round 2): a few fixed keys with defaults, stored in `app_settings`.

- `project_creation`: who may create projects, "admins" (default) or "everyone".
- `public_links`: whether dashboard share links may be public (anyone with the link, no
  login). Off by default; turning it off disables existing public links at once.
- `outside_emails` (Part 19): whether reports and alerts may go to addresses that aren't
  Vita users. Off by default; turning it off leaves those addresses out of the next sends.
"""

from typing import Any, Literal

from sqlalchemy.orm import Session

from app.models import AppSetting

ProjectCreation = Literal["admins", "everyone"]

DEFAULTS: dict[str, Any] = {
    "project_creation": "admins",
    "public_links": False,
    "outside_emails": False,
}


def get_setting(db: Session, key: str) -> Any:
    row = db.get(AppSetting, key)
    return DEFAULTS[key] if row is None else row.value


def all_settings(db: Session) -> dict[str, Any]:
    return {key: get_setting(db, key) for key in DEFAULTS}


def set_setting(db: Session, key: str, value: Any) -> None:
    assert key in DEFAULTS
    row = db.get(AppSetting, key)
    if row is None:
        db.add(AppSetting(key=key, value=value))
    else:
        row.value = value


def can_create_projects(db: Session, is_admin: bool) -> bool:
    return is_admin or get_setting(db, "project_creation") == "everyone"
