from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    String,
    Text,
    UniqueConstraint,
    func,
    true,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Project(Base):
    """A project (shown as a folder): owns its connections, uploads, datasets, saved
    queries, charts and dashboards. Everything from before projects is in "My workspace"."""

    __tablename__ = "projects"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # The unfinished setup wizard (step, choices; never passwords), to resume. NULL = none.
    setup_draft: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # The project's chart colors (Part 20 round 2). NULL = the built-in Vita palette.
    palette_id: Mapped[int | None] = mapped_column(
        ForeignKey("chart_palettes.id", ondelete="SET NULL", use_alter=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ProjectMember(Base):
    """A user's fixed role in a project (Part 18): viewer, editor or owner. Admins act as
    owners of every project without a row."""

    __tablename__ = "project_members"
    __table_args__ = (
        CheckConstraint("role IN ('viewer', 'editor', 'owner')", name="ck_project_members_role"),
    )

    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str] = mapped_column(String(10))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


def _project_fk(nullable: bool = False) -> Mapped[Any]:
    return mapped_column(
        ForeignKey("projects.id", ondelete="RESTRICT"), index=True, nullable=nullable
    )


class Connection(Base):
    """A saved connection to a user's database (not the Vita metadata DB)."""

    __tablename__ = "connections"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_connections_project_name"),
        CheckConstraint(
            "builtin IS NOT NULL OR project_id IS NOT NULL", name="ck_connections_project"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # NULL only for the built-in Uploads connection (shared by every project).
    project_id: Mapped[int | None] = _project_fk(nullable=True)
    name: Mapped[str] = mapped_column(String(100))
    db_type: Mapped[str] = mapped_column(String(20))  # "postgresql" | "mysql"
    host: Mapped[str] = mapped_column(String(255))
    port: Mapped[int]
    database: Mapped[str] = mapped_column(String(255))
    username: Mapped[str] = mapped_column(String(255))
    # NULL means "no password". Never expose this column through the API.
    password_encrypted: Mapped[str | None] = mapped_column(Text, nullable=True)
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    # A connection Vita manages itself ("uploads": the Uploads database). Can't be edited
    # or deleted through the API.
    builtin: Mapped[str | None] = mapped_column(String(20), unique=True, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    @property
    def has_password(self) -> bool:
        return self.password_encrypted is not None


class QueryHistory(Base):
    """One row per query run (successful or not)."""

    __tablename__ = "query_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    # SET NULL keeps the history when a connection is deleted.
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sql: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(10))  # "success" | "error"
    row_count: Mapped[int | None]
    duration_ms: Mapped[int]
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    # Who ran it (Part 18: users see their own history; admins everyone's). NULL = before.
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    connection: Mapped[Connection | None] = relationship()

    @property
    def connection_name(self) -> str | None:
        return self.connection.name if self.connection else None


class SavedQuery(Base):
    """A named SQL query saved from SQL Lab."""

    __tablename__ = "saved_queries"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = _project_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # SET NULL keeps the query when its connection is deleted.
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("connections.id", ondelete="SET NULL"), nullable=True, index=True
    )
    sql: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    connection: Mapped[Connection | None] = relationship()

    @property
    def connection_name(self) -> str | None:
        return self.connection.name if self.connection else None


class Dataset(Base):
    """A table or a SQL query on a connection, with column metadata and metrics.

    Charts (Part 6) build their SQL on top of a dataset; see app/datasets/.
    """

    __tablename__ = "datasets"
    __table_args__ = (
        CheckConstraint(
            "(kind = 'table' AND schema IS NOT NULL AND table_name IS NOT NULL AND sql IS NULL)"
            " OR (kind = 'sql' AND sql IS NOT NULL AND schema IS NULL AND table_name IS NULL)",
            name="ck_datasets_kind_fields",
        ),
        UniqueConstraint("project_id", "name", name="uq_datasets_project_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = _project_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # RESTRICT: a connection can't be deleted while datasets use it.
    connection_id: Mapped[int] = mapped_column(
        ForeignKey("connections.id", ondelete="RESTRICT"), index=True
    )
    kind: Mapped[str] = mapped_column(String(10))  # "table" | "sql"
    schema: Mapped[str | None] = mapped_column(String(255), nullable=True)
    table_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    sql: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Name of one of the dataset's temporal columns.
    main_time_column: Mapped[str | None] = mapped_column(String(255), nullable=True)
    # Things Vita changed on its own that the user should know about (dataset page), e.g.
    # a number column unmarked as time. [{"id", "message", "created_at"}]. NULL = none.
    notes: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    connection: Mapped[Connection] = relationship()
    columns: Mapped[list["DatasetColumn"]] = relationship(
        back_populates="dataset",
        cascade="all, delete-orphan",
        order_by="DatasetColumn.position",
    )
    metrics: Mapped[list["DatasetMetric"]] = relationship(
        back_populates="dataset",
        cascade="all, delete-orphan",
        order_by=lambda: [DatasetMetric.is_builtin.desc(), DatasetMetric.name],
    )

    @property
    def connection_name(self) -> str:
        return self.connection.name


class DatasetColumn(Base):
    __tablename__ = "dataset_columns"
    __table_args__ = (UniqueConstraint("dataset_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    position: Mapped[int] = mapped_column(default=0)  # order in the source
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    raw_type: Mapped[str] = mapped_column(String(255), default="")
    # What the database reports (refreshed on every sync) ...
    generic_type: Mapped[str] = mapped_column(String(20))
    # ... and the user's override (kept across syncs). Effective type = override or detected.
    generic_type_override: Mapped[str | None] = mapped_column(String(20), nullable=True)
    is_temporal: Mapped[bool] = mapped_column(default=False)
    # How a temporal column becomes a date (app/datasets/timecols.py): NULL = it is a date /
    # datetime; "year_number" (2006 -> 2006-01-01); "text_date" (read with
    # text_date_format); "pending" = a number / text column marked temporal before Part 13,
    # not checked yet (checked lazily, never at startup).
    time_kind: Mapped[str | None] = mapped_column(String(20), nullable=True)
    text_date_format: Mapped[str | None] = mapped_column(String(3), nullable=True)  # ymd/dmy/mdy
    # An identifier (row_id, postal_code...): not offered for SUM / AVG.
    is_identifier: Mapped[bool] = mapped_column(default=False)
    # Whole numbers between 1900 and 2100 without a year-like name: suggest "use as time".
    looks_like_years: Mapped[bool] = mapped_column(default=False)
    is_dimension: Mapped[bool] = mapped_column(default=False)
    is_hidden: Mapped[bool] = mapped_column(default=False)
    # The last sync didn't find this column. Kept so its settings return if it does.
    is_missing: Mapped[bool] = mapped_column(default=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Display labels for values ("1" -> "Lethbridge"), used in legends, axes and tables.
    # Keys are the values as text. NULL = none.
    value_labels: Mapped[dict[str, str] | None] = mapped_column(JSON, nullable=True)

    dataset: Mapped[Dataset] = relationship(back_populates="columns")

    @property
    def effective_type(self) -> str:
        return self.generic_type_override or self.generic_type


class DatasetMetric(Base):
    __tablename__ = "dataset_metrics"
    __table_args__ = (UniqueConstraint("dataset_id", "name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(255))
    label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expression: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    number_format: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # The built-in "count" metric: can't be deleted, expression is fixed.
    is_builtin: Mapped[bool] = mapped_column(default=False)

    dataset: Mapped[Dataset] = relationship(back_populates="metrics")


class Chart(Base):
    """A saved chart: a dataset, a chart type, and params = {query, display}."""

    __tablename__ = "charts"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_charts_project_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = _project_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # RESTRICT: a dataset can't be deleted while charts use it.
    dataset_id: Mapped[int] = mapped_column(
        ForeignKey("datasets.id", ondelete="RESTRICT"), index=True
    )
    viz_type: Mapped[str] = mapped_column(String(20))  # table | big_number | bar | line | pie
    params: Mapped[dict[str, Any]] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    dataset: Mapped[Dataset] = relationship()

    @property
    def dataset_name(self) -> str:
        return self.dataset.name


class Dashboard(Base):
    """A dashboard: a grid layout of chart and text tiles (see app/schemas/dashboards.py)."""

    __tablename__ = "dashboards"
    __table_args__ = (UniqueConstraint("project_id", "name", name="uq_dashboards_project_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = _project_fk()
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    # List of tiles; the source of truth for what the dashboard shows.
    layout: Mapped[list[dict[str, Any]]] = mapped_column(JSON)
    refresh_interval: Mapped[str] = mapped_column(String(10), default="off")
    # Chart-data cache lifetime for every tile (seconds; 0 = off). NULL = each chart's own.
    cache_ttl: Mapped[int | None] = mapped_column(nullable=True)
    # The filter bar: list of DashboardFilterDef (app/schemas/dashboards.py), defaults included.
    filters: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list, server_default="[]")
    # Clicking a chart element filters the other charts (Part 15).
    cross_filtering: Mapped[bool] = mapped_column(default=True, server_default=true())
    # Chart colors (Part 20 round 2): a palette instead of the project's (NULL = the project's)
    # and fixed colors for values ({"Casablanca": "#1f4e9c"}, matched case-insensitively).
    palette_id: Mapped[int | None] = mapped_column(
        ForeignKey("chart_palettes.id", ondelete="SET NULL"), nullable=True
    )
    value_colors: Mapped[dict[str, str]] = mapped_column(JSON, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    chart_links: Mapped[list["DashboardChart"]] = relationship(
        cascade="all, delete-orphan", passive_deletes=True
    )


class DashboardChart(Base):
    """Which charts a dashboard's layout uses; rebuilt from the layout on every save.
    RESTRICT: a chart can't be deleted (even directly in the DB) while a dashboard uses it."""

    __tablename__ = "dashboard_charts"

    dashboard_id: Mapped[int] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), primary_key=True
    )
    chart_id: Mapped[int] = mapped_column(
        ForeignKey("charts.id", ondelete="RESTRICT"), primary_key=True, index=True
    )


class User(Base):
    """A Vita user. The password is stored as an argon2 hash. Admins manage users and see
    every project (as an Owner); other users see the projects they are members of (Part 18)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    # The login name. Users created in the Users page log in with their email (username =
    # the email, lowercased); the first admin keeps VITA_ADMIN_USERNAME.
    username: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(String(100), default="")
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(default=False)
    is_disabled: Mapped[bool] = mapped_column(default=False)
    # A temporary password (new user, reset by an admin): only /api/auth works until changed.
    must_change_password: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class UserSession(Base):
    """A login session. Only a SHA-256 hash of the cookie token is stored."""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    user: Mapped[User] = relationship()


class LoginFailure(Base):
    """Failed logins per (username, client address), to slow down password guessing.
    Stored in the DB so it works across several backend workers."""

    __tablename__ = "login_failures"

    key: Mapped[str] = mapped_column(String(400), primary_key=True)
    count: Mapped[int] = mapped_column(default=0)
    first_failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ChartCacheEntry(Base):
    """A cached chart-data result (see app/charts/cache.py). Keyed by a hash of the connection
    (id + last change), the final SQL and the row limit, so any change to the chart, its
    dataset or the connection is a different key. Never used for SQL Lab."""

    __tablename__ = "chart_cache"

    id: Mapped[int] = mapped_column(primary_key=True)
    key: Mapped[str] = mapped_column(String(64), unique=True)
    connection_id: Mapped[int] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), index=True
    )
    result: Mapped[dict[str, Any]] = mapped_column(JSON)
    size_bytes: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class Upload(Base):
    """An uploaded file and its import into a table of the Uploads database (app/uploads/).
    From upload to import it waits on disk (`token` names the file); afterwards the file is
    deleted and this row is the record: what was imported, how, by whom, with what warnings."""

    __tablename__ = "uploads"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = _project_fk()
    token: Mapped[str] = mapped_column(String(64), unique=True)
    file_name: Mapped[str] = mapped_column(String(255))
    file_size: Mapped[int] = mapped_column(BigInteger)
    file_kind: Mapped[str] = mapped_column(String(10))  # csv | xlsx
    # pending (waiting for import) | importing | done | failed | cancelled | expired
    status: Mapped[str] = mapped_column(String(20), index=True)
    mode: Mapped[str] = mapped_column(String(10), default="create")  # create | replace | append
    options: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    table_schema: Mapped[str | None] = mapped_column(String(63), nullable=True)
    table_name: Mapped[str | None] = mapped_column(String(63), nullable=True)
    columns: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    row_count: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rows_done: Mapped[int] = mapped_column(BigInteger, default=0)
    progress: Mapped[float] = mapped_column(default=0.0)
    # Values that didn't fit their column ([{column, count, examples}]) and other notes.
    bad_values: Mapped[list[Any]] = mapped_column(JSON, default=list)
    warnings: Mapped[list[Any]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    dataset_id: Mapped[int | None] = mapped_column(
        ForeignKey("datasets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class RunningQuery(Base):
    """A user-DB query in progress that the browser can stop (Part 17): its run id (chosen by
    the browser) and the database session running it (Postgres backend pid, MySQL thread
    id). Stored in the DB so a Stop sent to another backend worker still finds it. A row
    with `cancelled` and no `backend_id` is a Stop that came before the query started."""

    __tablename__ = "running_queries"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # None: a Stop that came first (the query fills it in, sees `cancelled` and doesn't run).
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), nullable=True
    )
    backend_id: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    cancelled: Mapped[bool] = mapped_column(default=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# ---------- Part 18 round 2 ----------


class AppSetting(Base):
    """Admin settings, one row per key (`app/settings_store.py` has the keys and defaults)."""

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[Any] = mapped_column(JSON)


class DashboardShare(Base):
    """A read-only link to a dashboard. Members-only unless `is_public` (allowed only while the
    admin setting `public_links` is on, checked on every use)."""

    __tablename__ = "dashboard_shares"

    id: Mapped[int] = mapped_column(primary_key=True)
    dashboard_id: Mapped[int] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), index=True
    )
    token: Mapped[str] = mapped_column(String(64), unique=True)
    is_public: Mapped[bool] = mapped_column(default=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ActivityEntry(Base):
    """Who created, changed or deleted what in a project, and when (`app/activity.py`)."""

    __tablename__ = "activity_log"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Kept as written: the user may be renamed or the item deleted later.
    user_name: Mapped[str] = mapped_column(String(255))
    action: Mapped[str] = mapped_column(String(20))
    object_type: Mapped[str] = mapped_column(String(20))
    object_id: Mapped[int | None]
    object_name: Mapped[str] = mapped_column(String(255))
    detail: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )


# ---------- Part 19: scheduled reports and alerts ----------


class Schedule(Base):
    """A scheduled report (a dashboard or a chart, as CSV + a link) or an alert (a chart's
    number or a SQL query's one number checked against a condition). Run by the scheduler
    service (`app/schedules/`); `next_run_at` (UTC) is when it is due next.

    It runs as `owner_id` (the last person who saved or resumed it, Part 18 rules): when
    that person can no longer edit the project, it stops and `stopped_reason` says why."""

    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(String(10))  # report | alert
    name: Mapped[str] = mapped_column(String(200))
    # What it reads: a dashboard or a chart (reports), a chart or connection + SQL (alerts).
    dashboard_id: Mapped[int | None] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), index=True
    )
    chart_id: Mapped[int | None] = mapped_column(
        ForeignKey("charts.id", ondelete="CASCADE"), index=True
    )
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("connections.id", ondelete="CASCADE"), index=True
    )
    sql: Mapped[str | None] = mapped_column(Text)
    # Vita users (ids) and, when the admin allows it, outside addresses.
    recipient_user_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    recipient_emails: Mapped[list[str]] = mapped_column(JSON, default=list)
    # When: frequency every (minutes, alerts) / daily / weekly / monthly, at a local time.
    frequency: Mapped[str] = mapped_column(String(10))
    every_minutes: Mapped[int | None]
    time_of_day: Mapped[str] = mapped_column(String(5), default="08:00")  # HH:MM, local
    weekdays: Mapped[list[int]] = mapped_column(JSON, default=list)  # 1 = Monday ... 7
    day_of_month: Mapped[int | None]  # 1-31 (the last day in shorter months)
    timezone: Mapped[str] = mapped_column(String(64))
    # Reports: {"include_csv": bool}; alerts: condition, threshold, back_to_normal, cooldown.
    options: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_paused: Mapped[bool] = mapped_column(default=False)
    stopped_reason: Mapped[str | None] = mapped_column(String(500))
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Alerts: "normal" / "triggered", the last value checked, when it last emailed.
    alert_state: Mapped[str] = mapped_column(String(10), default="normal")
    last_value: Mapped[float | None]
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ScheduleRun(Base):
    """One run of a schedule: sent / failed / checked (an alert check that sent nothing) /
    running (claimed, not finished) / queued ("Send now", waiting for the scheduler)."""

    __tablename__ = "schedule_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[int] = mapped_column(
        ForeignKey("schedules.id", ondelete="CASCADE"), index=True
    )
    trigger: Mapped[str] = mapped_column(String(10))  # schedule | manual
    status: Mapped[str] = mapped_column(String(10), default="running")
    # What happened, in plain words ("Sent to 3 people", "above 100: 120", the error).
    message: Mapped[str | None] = mapped_column(String(1000))
    value: Mapped[float | None]
    recipients: Mapped[int] = mapped_column(default=0)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Who pressed "Send now" (manual runs; the activity log names them).
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class RenderToken(Base):
    """A key for the scheduler's headless browser to draw one run's charts (Part 19 round 2).

    The URL token opens once (`used_at`) and only until `expires_at`; opening gives the page
    a session key (stored hashed like the token) for that run's charts and datasets only,
    read with the owner's access. Both die at `expires_at` (set to now when the run ends)."""

    __tablename__ = "render_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(
        ForeignKey("schedule_runs.id", ondelete="CASCADE"), index=True
    )
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    mode: Mapped[str] = mapped_column(String(10))  # images | pdf
    chart_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    dashboard_id: Mapped[int | None]
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    session_hash: Mapped[str | None] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ChartPalette(Base):
    """A client's chart colors (Part 20 round 2): 2-12 colors in order, their dark-mode
    versions (generated, editable) and fixed colors for values. It belongs to a project;
    `is_shared` (admins) lets every project use it. The built-in Vita palette is not a row."""

    __tablename__ = "chart_palettes"
    __table_args__ = (
        UniqueConstraint("project_id", "name", name="uq_chart_palettes_project_name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(100))
    colors: Mapped[list[str]] = mapped_column(JSON)
    dark_colors: Mapped[list[str]] = mapped_column(JSON)
    value_colors: Mapped[dict[str, str]] = mapped_column(JSON, default=dict)
    is_shared: Mapped[bool] = mapped_column(default=False, server_default="false")
    created_by: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
