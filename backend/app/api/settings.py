"""Admin settings (Part 18 round 2): `/api/settings`. Every user may read them (the UI hides
"New project" and the public-link option); only admins change them.

Email (Part 19): `/api/settings/email` shows admins whether SMTP is set up (from .env, never
the password) and `/api/settings/email/test` sends a test email.
"""

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from app.api.auth import CurrentUser
from app.api.users import DbSession
from app.permissions import require_admin
from app.schedules import mailer
from app.schedules.runner import user_email
from app.schemas.schedules import EMAIL, EmailStatusOut, TestEmailIn
from app.settings_store import ProjectCreation, all_settings, set_setting

router = APIRouter(prefix="/api/settings", tags=["settings"])


class SettingsOut(BaseModel):
    project_creation: ProjectCreation
    public_links: bool
    outside_emails: bool


class SettingsIn(BaseModel):
    """Only the fields given change."""

    project_creation: ProjectCreation | None = None
    public_links: bool | None = None
    outside_emails: bool | None = None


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


@router.get("/email", response_model=EmailStatusOut)
def email_status(user: CurrentUser) -> EmailStatusOut:
    require_admin(user)
    return EmailStatusOut.model_validate(mailer.status())


class TestEmailOut(BaseModel):
    to: str


@router.post("/email/test", response_model=TestEmailOut)
def send_test_email(payload: TestEmailIn, user: CurrentUser) -> TestEmailOut:
    require_admin(user)
    to = (payload.to or "").strip().lower() or user_email(user)
    if not to:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Your account has no email address: type one."
        )
    if not EMAIL.match(to):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Not an email address: {to}")
    email = mailer.Email(
        to=[to],
        subject="Vita test email",
        text="This is a test email from Vita. Reports and alerts can be sent.",
    )
    try:
        mailer.get_mailer().send(email)
    except mailer.MailError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from None
    return TestEmailOut(to=to)
