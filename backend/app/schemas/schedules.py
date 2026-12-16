"""Scheduled reports and alerts (Part 19): request and response shapes."""

import re
from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from app.schedules.timing import MIN_EVERY_MINUTES, valid_timezone

Kind = Literal["report", "alert"]
Frequency = Literal["every", "daily", "weekly", "monthly"]
Condition = Literal["above", "below", "change"]
# A report's email: chart images (values, table previews, images), the dashboard as a PDF,
# or only the data as CSV files.
ReportFormat = Literal["images", "pdf", "csv"]

EMAIL = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+$")
TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
MAX_RECIPIENTS = 50


class ScheduleIn(BaseModel):
    kind: Kind
    name: str = Field(min_length=1, max_length=200)
    # What it reads. Reports: a dashboard or a chart. Alerts: a chart (its number) or SQL.
    dashboard_id: int | None = None
    chart_id: int | None = None
    connection_id: int | None = None
    sql: str | None = Field(default=None, max_length=100_000)
    # Needed only for SQL on the built-in Uploads connection (which belongs to no project).
    project_id: int | None = None

    recipient_user_ids: list[int] = Field(default_factory=list, max_length=MAX_RECIPIENTS)
    recipient_emails: list[str] = Field(default_factory=list, max_length=MAX_RECIPIENTS)

    frequency: Frequency
    every_minutes: int | None = Field(default=None, ge=MIN_EVERY_MINUTES, le=7 * 24 * 60)
    time_of_day: str = "08:00"
    weekdays: list[int] = Field(default_factory=list, max_length=7)
    day_of_month: int | None = Field(default=None, ge=1, le=31)
    timezone: str = "UTC"

    # Reports. CSV files are attached when asked for (always with "csv").
    include_csv: bool = True
    format: ReportFormat = "images"
    # Alerts.
    condition: Condition = "above"
    threshold: float = 0
    notify_back_to_normal: bool = False
    cooldown_minutes: int = Field(default=60, ge=0, le=30 * 24 * 60)

    @field_validator("recipient_emails")
    @classmethod
    def _emails(cls, value: list[str]) -> list[str]:
        cleaned = [e.strip().lower() for e in value if e.strip()]
        bad = [e for e in cleaned if not EMAIL.match(e)]
        if bad:
            raise ValueError(f"Not an email address: {', '.join(bad)}")
        return list(dict.fromkeys(cleaned))

    @field_validator("time_of_day")
    @classmethod
    def _time(cls, value: str) -> str:
        if not TIME.match(value):
            raise ValueError("Use HH:MM (24 hours)")
        return value

    @field_validator("timezone")
    @classmethod
    def _zone(cls, value: str) -> str:
        if not valid_timezone(value):
            raise ValueError(f"Unknown timezone {value}")
        return value

    @model_validator(mode="after")
    def _check(self) -> Self:
        targets = [self.dashboard_id, self.chart_id, self.connection_id]
        if sum(t is not None for t in targets) != 1:
            raise ValueError("Pick one thing to send: a dashboard, a chart or a SQL query")
        if self.kind == "report":
            if self.connection_id is not None:
                raise ValueError("A report sends a dashboard or a chart")
            if self.frequency == "every":
                raise ValueError("Reports are daily, weekly or monthly")
        elif self.dashboard_id is not None:
            raise ValueError("An alert watches a chart's number or a SQL query")
        if self.connection_id is not None and not (self.sql or "").strip():
            raise ValueError("Write the SQL that returns the number")
        if self.frequency == "weekly":
            if not self.weekdays or any(d < 1 or d > 7 for d in self.weekdays):
                raise ValueError("Pick at least one day of the week")
            self.weekdays = sorted(set(self.weekdays))
        if self.frequency == "monthly" and self.day_of_month is None:
            raise ValueError("Pick a day of the month")
        if self.frequency == "every" and self.every_minutes is None:
            raise ValueError("Say how often to check")
        if not self.recipient_user_ids and not self.recipient_emails:
            raise ValueError("Add at least one recipient")
        return self


class RecipientOut(BaseModel):
    id: int
    name: str
    email: str | None


class RunOut(BaseModel):
    id: int
    trigger: str
    status: str
    message: str | None
    value: float | None
    recipients: int
    started_at: datetime
    finished_at: datetime | None


class ScheduleOut(BaseModel):
    id: int
    project_id: int
    kind: Kind
    name: str
    dashboard_id: int | None
    chart_id: int | None
    connection_id: int | None
    sql: str | None
    # "Sales overview" (a dashboard), "Revenue" (a chart) or the connection's name.
    target_name: str
    recipient_user_ids: list[int]
    recipient_emails: list[str]
    recipients: list[RecipientOut]
    frequency: Frequency
    every_minutes: int | None
    time_of_day: str
    weekdays: list[int]
    day_of_month: int | None
    timezone: str
    schedule_text: str
    include_csv: bool
    format: ReportFormat
    condition: Condition
    threshold: float
    notify_back_to_normal: bool
    cooldown_minutes: int
    is_paused: bool
    stopped_reason: str | None
    next_run_at: datetime | None
    last_run_at: datetime | None
    last_run: RunOut | None
    alert_state: str
    last_value: float | None
    owner_name: str | None
    created_at: datetime
    # The caller may edit, pause, delete and send it (an Editor or more of its project).
    can_edit: bool


class EmailStatusOut(BaseModel):
    configured: bool
    host: str | None
    port: int
    user: str | None
    from_address: str | None
    tls: str
    has_password: bool


class TestEmailIn(BaseModel):
    # Default: the admin's own address.
    to: str | None = Field(default=None, max_length=255)
