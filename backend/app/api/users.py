"""Users (/api/users, Part 18): admins create users with a temporary password, disable them,
reset passwords and make other admins. Users are never deleted (their history stays);
a disabled user can't log in and is logged out everywhere."""

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import auth
from app.api.auth import require_user
from app.db import get_db
from app.models import ProjectMember, User
from app.permissions import require_admin

router = APIRouter()

DbSession = Annotated[Session, Depends(get_db)]


def admin_user(user: Annotated[User, Depends(require_user)]) -> User:
    require_admin(user)
    return user


AdminUser = Annotated[User, Depends(admin_user)]

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


class UserCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=255, pattern=EMAIL_PATTERN)
    password: str = Field(max_length=auth.MAX_PASSWORD_LENGTH)
    is_admin: bool = False


class UserUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    # None only for a user without one (the first admin logs in with a username).
    email: str | None = Field(default=None, min_length=3, max_length=255, pattern=EMAIL_PATTERN)
    is_admin: bool
    is_disabled: bool


class PasswordReset(BaseModel):
    password: str = Field(max_length=auth.MAX_PASSWORD_LENGTH)


class UserAdminOut(BaseModel):
    id: int
    username: str
    name: str
    email: str | None
    is_admin: bool
    is_disabled: bool
    must_change_password: bool
    project_count: int
    created_at: datetime


def _out(db: Session, user: User) -> UserAdminOut:
    count = db.scalar(
        select(func.count()).select_from(ProjectMember).where(ProjectMember.user_id == user.id)
    )
    return UserAdminOut(
        id=user.id,
        username=user.username,
        name=user.name or user.username,
        email=user.email,
        is_admin=user.is_admin,
        is_disabled=user.is_disabled,
        must_change_password=user.must_change_password,
        project_count=count or 0,
        created_at=user.created_at,
    )


def _check_password(password: str) -> None:
    problem = auth.password_problem(password)
    if problem:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, problem)


def _email_taken(db: Session, email: str, user_id: int | None = None) -> bool:
    stmt = select(User.id).where(
        (func.lower(User.email) == email) | (func.lower(User.username) == email)
    )
    if user_id is not None:
        stmt = stmt.where(User.id != user_id)
    return db.scalar(stmt) is not None


def _taken() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "A user with this email already exists.")


def _get_or_404(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


def _commit(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _taken() from None


@router.get("", response_model=list[UserAdminOut])
def list_users(db: DbSession, _: AdminUser) -> list[UserAdminOut]:
    users = db.scalars(select(User).order_by(func.lower(User.name), User.id))
    return [_out(db, u) for u in users]


@router.post("", response_model=UserAdminOut, status_code=status.HTTP_201_CREATED)
def create_user(payload: UserCreate, db: DbSession, _: AdminUser) -> UserAdminOut:
    """The user logs in with their email and the temporary password, then must choose
    their own."""
    email = payload.email.strip().lower()
    _check_password(payload.password)
    if _email_taken(db, email):
        raise _taken()
    user = User(
        username=email[:100],
        name=payload.name.strip(),
        email=email,
        password_hash=auth.hash_password(payload.password),
        is_admin=payload.is_admin,
        must_change_password=True,
    )
    db.add(user)
    _commit(db)
    db.refresh(user)
    return _out(db, user)


@router.put("/{user_id}", response_model=UserAdminOut)
def update_user(user_id: int, payload: UserUpdate, db: DbSession, me: AdminUser) -> UserAdminOut:
    user = _get_or_404(db, user_id)
    if user.id == me.id and (payload.is_disabled or not payload.is_admin):
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "You can't disable yourself or remove your own admin role."
        )
    email = payload.email.strip().lower() if payload.email else None
    if email is None and user.email is not None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Enter an email address.")
    if email is not None and _email_taken(db, email, user.id):
        raise _taken()
    if email is not None and user.email is not None and user.username == user.email:
        user.username = email[:100]  # they log in with their email
    user.name = payload.name.strip()
    user.email = email
    user.is_admin = payload.is_admin
    if payload.is_disabled and not user.is_disabled:
        auth.end_all_sessions(db, user.id)
    user.is_disabled = payload.is_disabled
    _commit(db)
    db.refresh(user)
    return _out(db, user)


@router.post("/{user_id}/password", response_model=UserAdminOut)
def reset_password(
    user_id: int, payload: PasswordReset, db: DbSession, me: AdminUser
) -> UserAdminOut:
    """A new temporary password: the user is logged out and must choose a new one."""
    user = _get_or_404(db, user_id)
    if user.id == me.id:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Change your own password in your account menu."
        )
    _check_password(payload.password)
    auth.set_password(user, payload.password)
    user.must_change_password = True
    auth.end_all_sessions(db, user.id)
    db.commit()
    db.refresh(user)
    return _out(db, user)
