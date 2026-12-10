from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=5000)


class SetupDraftIn(BaseModel):
    # What the wizard needs to resume (step, source, table, marks, SQL...). Never secrets.
    draft: dict[str, Any]


class ProjectDashboard(BaseModel):
    id: int
    name: str
    chart_count: int


class ProjectOut(BaseModel):
    id: int
    name: str
    description: str | None
    dashboard_count: int
    dataset_count: int
    chart_count: int
    connection_count: int
    saved_query_count: int
    # Where its data comes from: a connected database, an uploaded file, or both.
    sources: list[Literal["database", "file"]]
    # The most recently changed dashboards (at most 3: the papers in the folder).
    dashboards: list[ProjectDashboard]
    # The unfinished setup wizard (None = none).
    setup_draft: dict[str, Any] | None = None
    # The current user's role (an admin is an owner everywhere).
    role: Literal["viewer", "editor", "owner"] = "owner"
    created_at: datetime
    updated_at: datetime


ProjectRole = Literal["viewer", "editor", "owner"]


class MemberOut(BaseModel):
    user_id: int
    name: str
    email: str | None
    username: str
    role: ProjectRole
    is_disabled: bool


class MemberIn(BaseModel):
    role: ProjectRole


class CandidateOut(BaseModel):
    """A person who can be added to the project (Members panel)."""

    user_id: int
    name: str
    email: str | None
    username: str


class ActivityOut(BaseModel):
    """One line of a project's activity log (Part 18 round 2)."""

    id: int
    user_id: int | None
    user_name: str
    action: str
    object_type: str
    object_id: int | None
    object_name: str
    detail: str | None
    created_at: datetime
