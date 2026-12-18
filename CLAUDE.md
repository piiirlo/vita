# CLAUDE.md

## Project goal
A self-hosted data visualization tool — a much simpler alternative to Apache Superset.
Connect a database, write SQL, turn results into charts, and put charts on dashboards.
Several users with fixed roles per project (Part 18).

## Tech stack
- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.x, Alembic (migrations), Pydantic (schemas)
- **App metadata DB:** PostgreSQL 16 — stores connections, queries, charts, dashboards
- **Frontend:** React + TypeScript + Vite, Tailwind CSS v4, Radix primitives (shadcn-style, in
  `src/components/ui/`), lucide-react icons, cmdk (command palette), GSAP (motion)
- **Charts / editor / grid:** Apache ECharts, Monaco, react-grid-layout
- **Runtime:** everything runs with Docker Compose

## Build plan
One part at a time, in order:

1. **Foundation** — repo, backend, frontend, DB, Docker *(done)*
2. **Database connections** — save, test, browse schemas/tables/columns; encrypted credentials *(done)*
3. **Query engine** — run SQL with row limits, timeouts, clean errors *(done)*
4. **SQL editor** — Monaco, results table, schema browser, saved queries *(done)*
5. **Datasets** — table or saved query + column metadata, time column
6. **Chart builder** — table, big number, bar, line; backend generates SQL from chart config
7. **Dashboards** — grid layout, save positions, refresh *(done)*
8. **Polish** — simple login, loading/error states, CSV export *(done)*
9. **Visual redesign ("Observatory")** — tokens, shell, every page; no feature changes *(done)*
10. **Fixes from real usage** — Customize tab, pie/donut, chart-data cache, value labels,
    schema diagram, 24-column grid with 8 resize handles, unsaved-chart warning *(done)*
11. **More chart types** (15) — chart type gallery, area, combo, treemap, funnel, gauge,
    pivot table (date buckets), heatmap (time parts), scatter / bubble, histogram, world map
    *(done)*
12. **CSV and Excel uploads** — a file becomes a table in the built-in Uploads database and a
    dataset. Round 1 *(done)*: CSV / TSV, the Uploads database and roles, the basic flow.
    Round 2 *(done)*: Excel, adjust panel polish, Replace / Append file, delete behavior,
    the dataset's file panel, uploads in backups.
13. **Fixes from real usage, round 2** — data correctness (year-number / text-date time
    columns, friendly query errors, raw grain and dimension x axis for line / area,
    code-like upload columns, readable upload dates); the chart editor (Data / Customize
    redesign, custom SQL metrics, conditional + per-series colors, big number position,
    save to a dashboard); dashboard free placement, auto-fit and Tidy up *(done)*
14. **Projects** — home = projects as folders; a project owns its connections, uploads,
    datasets, saved queries, charts and dashboards; the 4-step setup wizard; a dashboard's
    "Add a chart"; Ink / Paper / Clay design (`design/projects-prototype.html`) *(done)*
15. **Dashboard filters** — filter bar (time range, values, number range), targeting by column
    name, values in the URL, defaults; cross-filtering; dependent values filters *(done)*
16. **Visual redesign** — `design/vita-design.md`: tokens, Urbanist, motion, sidebar
    shell, every component, Monaco and ECharts themes; no feature changes *(done)*
17. **Clean-up and small features** — time cross-filter (a clicked period), time parts on bar /
    line x axes, real Stop (cancel on the database), suggested links in the schema diagram,
    flaky tests fixed at the root, npm audit *(done)*
18. **Users, roles and sharing** — Round 1 *(done)*: Admin / normal users, fixed project roles
    (Viewer / Editor / Owner), Users page, Members panel, every rule enforced in the backend.
    Round 2 *(done)*: per-project upload schemas and roles, "Who can create projects", share a
    dashboard by link (members / public), the activity log.
19. **Scheduled reports and alerts** — Round 1 *(done)*: SMTP email (Mailpit in dev), the
    scheduler service, reports (dashboard / chart as CSV + link), alerts (a chart's number or
    SQL: above / below / change %, quiet until normal, cooldown), the Reports & alerts page.
    Round 2 *(done)*: HTML emails in the Vita look (values formatted like the charts, table
    previews, chart images as CID attachments; PDF or CSV-only formats), headless Chromium in
    the scheduler image, single-use render tokens, the email size cap, "Add email" for admins.

20. **Vita's identity** — `design/vita-type-proposals.html`. Round 1 *(done)*: the logo
    (wordmark + three rising bars, favicon / app / PWA icons), type (Urbanist 500 titles and
    key figures, Inter UI, JetBrains Mono code; max weight 600, sentence case), the Vita chart
    palette, the Grow loader, login and empty states, copy pass, template names removed.
    Round 2 *(done)*: client color palettes (per project, shared by admins, dashboard
    overrides, fixed value colors, checks + "Suggest a better order", JSON import / export).

**Out of scope for v1:** configurable permissions (roles are fixed), chart types beyond the 15
of Part 11.

## Working rules
- Work on one part at a time. Don't start the next part unless asked.
- Keep things simple and readable over clever.
- TypeScript strict mode on the frontend; type hints everywhere in Python.
- Write pytest tests for backend endpoints.
- Secrets go in `.env` (with a committed `.env.example`), never in code.

### `superset-reference/`
This folder may contain the Apache Superset source code. It is **read-only reference material**:
- Read it to learn how Superset solves a problem, then write a simpler version here.
- Never import from it.
- If any code is copied directly, keep the Apache 2.0 license notice in that file.
- It must stay in `.gitignore`.

## Off-limits (confidential data)
- Never start, stop, rebuild, query, seed, back up, restore or
  screenshot the prod stack (docker-compose.prod.yml, project
  vita-prod, 127.0.0.1:8080). Use only the dev stack for all checks.
- Never connect to, query or inspect anything on port 5440 or the
  gold-local stack (C:\Projects\gold-local), and never read files in
  that folder.
- If a task seems to need the prod stack, stop and ask me.

## Layout
- `backend/` — FastAPI app (`app/`), Alembic migrations (`alembic/`), tests (`tests/`)
  - `app/engines.py` — builds SQLAlchemy engines for *user* databases (NullPool, 5s connect
    timeout). Reuse it for anything that talks to a user DB (query engine, datasets, charts).
  - `app/db_errors.py` — turns driver errors into human-readable messages. Reuse it too.
  - `app/query/` — the query engine. **Always use `run_query(details, sql, limit, timeout)`**
    to run SQL on a user database (chart builder too); never execute user SQL directly.
    Safety layers: sqlglot check (one statement, read queries only; `validate.py`), a
    read-only transaction that is always rolled back, server-side timeout + client-side
    guard, and at most limit + 1 rows fetched (Postgres server-side cursor; MySQL outer
    LIMIT capped). Errors are `QueryError(kind, message, line, column, title, hint, raw)`:
    `__post_init__` fills `title` / `hint` (plain language) from the kind and the database's
    text via `errors.explain` (type mismatch on date functions, unknown column / table /
    function, division by zero, permission, timeout, connection lost, syntax); unrecognized
    errors keep `title` None and show `message`. `raw` is the driver's own text ("Details").
    Every run via the API is logged in `query_history`.
    Stop (Part 17, `cancel.py`): `/api/query` and `/api/chart-data` take a browser-chosen
    `run_id`; `tracked()` gives run_query an `on_start` callback that stores the session id
    (Postgres backend pid / MySQL thread id) in `running_queries` (metadata DB, so any worker
    can stop it); `POST /api/query/cancel {run_id}` (always 204) runs `pg_cancel_backend` /
    `KILL QUERY` on a new connection; a Stop before the start leaves a `cancelled` row (the
    query never runs); stopped queries fail with kind `cancelled`. Frontend: `cancellable()`
    (api/http.ts) wraps `runQuery` / `fetchChartData`: aborting the signal in flight sends the
    cancel (SQL Lab Stop, a newer run, tiles unmounting); nothing after it finished. Tests
    monkeypatch `app.query.cancel.SessionLocal`. MySQL KILL QUERY is untested here.
  - `app/browsing.py` — column metadata for a table. Falls back to `information_schema` on
    Postgres servers that deny access to system catalogs (e.g. public RNAcentral). Reuse it.
  - `app/diagram.py` — one schema's tables, columns, PK/FK markers and foreign keys for the
    Browse diagram (`GET /api/connections/{id}/schemas/{schema}/diagram`). One inspector pass
    (`get_multi_*`), same `information_schema` fallback (which only shows constraints on tables
    the user has more than SELECT on); at most 1000 tables (`truncated`).
  - `app/crypto.py` — Fernet encryption of saved passwords (`VITA_SECRET_KEY`). Passwords are
    never returned by the API (only `has_password`); response schemas must not include them.
    `password_encrypted` NULL = no password. Save/test password rules: `clear_password` → none,
    non-empty password → use it, empty → keep the saved one.
  - `app/api/saved_queries.py` — saved queries CRUD (`/api/saved-queries`).
  - `app/datasets/` — datasets logic, no FastAPI imports (the chart builder reuses it);
    API in `app/api/datasets.py` (`/api/datasets`: the router, dataset endpoints,
    `ensure_time_columns`), split by job into `datasets_common.py` (loading, response shape),
    `datasets_usage.py` (409s for charts / filters / tables), `datasets_columns.py` (column
    rules), `datasets_metrics.py` (metric endpoints, included in the router) and
    `datasets_values.py` (column values). Tests monkeypatch `app.api.datasets.check_pending`
    / `MAX_COLUMN_VALUES`: keep those used from there.
    `sql.py`: `from_clause` / `select_sql` build SQL with sqlglot only (always-quoted
    identifiers; kind=sql becomes `(<sql>) AS "virtual_table"`, keeping the user's own quoting).
    `checks.py`: SQL dataset check (Part 3 rules + must be a SELECT; warns on ORDER BY/LIMIT)
    and `parse_metric_expression` (exactly one expression; no clauses, alias or writes).
    `sync.py`: generic types come from cursor metadata of `SELECT * ... LIMIT 0`, never from
    row values; the merge keeps user settings and marks vanished columns `is_missing`.
    `run.py`: preview, metric validation and `time_extent` (MIN/MAX of a time column; API
    `GET /api/datasets/{id}/time-extent?column=`), all via `run_query`.
    The user's type override is `generic_type_override` (sync refreshes `generic_type`).
    Columns can have `value_labels` ({"1": "Lethbridge"}): in column settings, omitted =
    unchanged, `{}` = clear; the frontend shows them in legends, axes, tables and pie slices.
    The built-in `count` metric (`is_builtin`) can't be deleted. Datasets → connections FK is
    RESTRICT; deleting a used connection returns 409 listing the datasets.
  - `app/charts/` — chart query builder (no FastAPI imports). `build_chart_query(dataset,
    db_type, viz_type, ChartQuery, today)` validates the query against the dataset and returns
    SQL built only from sqlglot ASTs on top of `from_clause`; run it with `run_query`.
    `timegrain.py` (bucket is always a DATE; Postgres `CAST(DATE_TRUNC(..) AS DATE)`, MySQL
    templates, weeks start Monday), `timerange.py` ([start, end) dates from `today`),
    `filters.py` (values become typed sqlglot literals; LIKE = contains, wildcards escaped).
    Series top-N is a JOIN on a derived table with `<=>` / `IS NOT DISTINCT FROM` (MySQL
    can't LIMIT inside IN). GROUP BY repeats expressions (Postgres would read an alias as the
    raw column); ORDER BY uses output names with explicit NULLS-lowest ordering (otherwise
    sqlglot emulates with CASE on MySQL). SQL gets `LIMIT row_limit + 1` so `truncated` is exact.
    Pie and treemap (`build_top_n`): one metric, no grain, one dimension (treemap: one or two
    levels); `series_limit` = top N outer values, the rest is one row with `__other` = 1 (and
    every level NULL) computed in SQL (LEFT JOIN on the top N), so "Other" is right for AVG /
    COUNT DISTINCT too. Area = line, combo = bar's x axis without a series, funnel = one
    dimension + one metric, gauge = one total: all through `build`; `_check_shape` has the
    rules per type. Pivot tables (`build_pivot`): `dimensions` = rows, `column_dimensions` =
    columns (at most 3 / 2), metrics; with `totals` every (row prefix × column prefix) level
    is grouped **in SQL** (Postgres `GROUPING SETS`, one scan; MySQL has none: `UNION ALL`, one
    branch per level), each row tagged `__row_level` / `__col_level` (how many dims are
    grouped) so a real NULL is never a total. The browser only lays it out.
    Dimensions can be a date bucket or a time part of a time column: `"order_date@month"`
    (day / week / month / quarter / year: `time_bucket`, a DATE) or `"created_at@day_of_week"`
    (`timegrain.time_part`: day_of_week 1 = Monday ... 7 on both databases — Postgres
    `EXTRACT(ISODOW)`, MySQL `WEEKDAY() + 1` —, hour_of_day, month_of_year; integers).
    `_Builder.dim(ref)` resolves every dimension (all chart types, pivot rows / columns,
    series); the output column is named by the ref. No hour for plain DATE columns.
    Heatmap = two dimensions + one metric, ordered by both. Scatter = 2-3 metrics (x, y,
    size) + one dimension (a point each) + optional series (color), never a top-N join.
    World map = one dimension + one metric (matching countries is in the browser).
    Histogram (`build_histogram`, `ChartQuery.bins` = {column, count | width}): a fixed
    width bins FLOOR(x / width) (aligned to multiples, negatives fine); a number of bins
    splits [MIN, MAX] of the filtered rows (a CROSS JOIN on the bounds; MAX in the last bin;
    one distinct value = one bin; x cast to float first: MySQL rounds DECIMAL division). Rows
    without a value are bin NULL. Output `__bin`, `__bin_start`, `__bin_end`, metric; the
    range is computed outside the grouping (MySQL's ONLY_FULL_GROUP_BY). Chart-data responses carry `range_start`/`range_end`
    (the range filtered on, days inclusive). An ungrouped total over a time range gets a hidden
    last column `__first_time` = MIN(time column) (`rows_probe`); the API strips it and returns
    **no rows** when it is NULL, so "no data in the range" (big number shows "-" + the hint)
    never looks like a real total of 0.
    `cache.py`: chart-data cache in the metadata DB (`chart_cache`), key = sha256(connection id
    + its `updated_at`, final SQL, row limit), so a changed chart/dataset/connection never gets
    a stale result. Request `cache_ttl` (seconds, 0 = off, null = 10 min) and `refresh` (skip
    it); response `cached_at`. Writes drop expired entries and enforce the size cap
    (`VITA_CACHE_MAX_MB`, oldest first); results over 5 MB aren't cached. The insert commits
    first; cleanup runs behind `pg_try_advisory_xact_lock` (one at a time, others skip it:
    parallel cleanups deadlocked), and a failed cache write never fails the request. **Never** use it for
    SQL Lab.
    Query model: `app/schemas/charts.py`. API: `app/api/charts.py` (`POST /api/chart-data`,
    not logged; `/api/charts` CRUD, params = {query, display}). Charts → datasets FK RESTRICT.
    `tests/test_charts_mysql.py` runs only with `VITA_TEST_MYSQL_HOST` (throwaway mysql:8.4
    container on the compose network; see the file's docstring).
  - Users and roles (Part 18): `app/permissions.py` is the one place for who may do what.
    `users`: `is_admin`, `is_disabled`, `must_change_password` (a temporary password: new user or
    an admin's reset; `require_user` answers 403 `{code: "password_change_required"}` everywhere
    but /api/auth until changed), `name`, `email` (users created in the Users page log in with
    it: username = email; login accepts either). `project_members` (project, user, role viewer /
    editor / owner); admins act as owners everywhere without a row; a project creator becomes its
    owner (`add_owner`); a project keeps one active owner (409). Migration 0019 made every
    existing user an admin and owner of every project. `require_role(db, user, project, need)`:
    not a member → 404 (as if it didn't exist), role too low → 403; `project_ids` filters lists
    (None = admin). **Every endpoint takes `user: CurrentUser` (api/auth.py) and checks the
    project of what it touches**; `resolve_project(..., user=, need=)` checks the target
    project of creates (default "editor"; connections "owner"). Viewer: dashboards, charts and
    datasets read-only (GET), time extent, nothing else (no SQL Lab, saved queries, connections,
    dataset lists, preview, uploads). Editor: everything in the project, uses its connections.
    Owner: + members, connections (create / edit / delete / form test), rename / delete the
    project. `/api/users` (admins): create (temporary password), edit, disable (ends sessions),
    reset password; never delete; an admin can't disable or demote themselves.
    `/api/projects/{id}/members` (+ `/candidates`, PUT / DELETE `/{user_id}`): owners.
    Viewers' data (`api/viewer_access.py`): chart-data needs `chart_id` + `dashboard_id` (a saved
    chart on a dashboard they can see) and a query equal to the saved one or narrower (fields
    empty or equal, dimensions a prefix, row limit lower; time range and sort free; viz = the
    chart's, big_number, or line for a big number's trend); dashboard filters must be the
    dashboard's own (id, kind, column) or cross filters on a column its charts group by; the
    response's `sql` is empty. Values of a values filter need `dashboard_id` too. The Uploads
    connection (no project) is usable by editors of any project; every query on it runs as
    **one project's own database role** (`saved_connection_details(conn, project_id)`: datasets
    and charts their project, SQL Lab `QueryRequest.project_id`, browsing `?project_id=`;
    without a project: the shared reader, which reads nothing), so the database keeps
    projects apart (`tests/test_upload_isolation.py`: raw SQL, query_to_xml, SET ROLE).
    Round 2: admin settings (`app/settings_store.py`, table `app_settings`, `/api/settings`:
    read by everyone, changed by admins): `project_creation` "admins" (default) / "everyone"
    (enforced in `create_project`), `public_links` (off). Share links (`app/api/shares.py`,
    `dashboard_shares`: random token, `is_public`, `expires_at`, `revoked_at`): Editors list /
    create / revoke under `/api/dashboards/{id}/shares`; `/api/shared/{token}` (+
    `/chart-data`, `/values`, `/time-extent`) is the one router without `require_user`:
    members-only links need a logged-in member (401 / 404), public ones work only while
    `public_links` is on (410 otherwise, also expired / revoked); data goes through the same
    checks as Viewers (`viewer_access.check_tile_query` / `check_filter_values`, the runners
    `charts.run_chart_data` / `datasets.time_extent_of`), never SQL (datasets stripped by
    `_bare`). Activity log (`app/activity.py` `record(...)`, table `activity_log`, names copied
    in): every create / change / delete endpoint, members, shares and finished uploads add an
    entry committed with the change; `GET /api/projects/{id}/activity?before=` (owners). Query history has `user_id`: users see their
    own. Tests: `tests/test_permissions.py` (each role × each endpoint; the conftest user is an
    admin).
  - Client palettes (Part 20 round 2): `app/palettes/` (no FastAPI): `colors.py` (Lab, CIEDE2000,
    WCAG, Machado protan / deutan, `dark_version`: L* +8 within 58-84, same hue), `validate.py`
    (the Round 1 rules as warnings, never blocking: contrast 3:1 on each card, lightness band,
    chroma, ΔE pairs / neighbors, colorblind neighbors; **frontend `palettes/validate.ts` has the
    same rules and wording: change both**, `palettes.test.ts` pins the backend's results),
    `resolve.py` (`usable` = same project or shared; dashboard palette > project palette > Vita;
    value colors: dashboard's over the palette's, case-insensitive). Table `chart_palettes`
    (project, name unique per project, colors / dark_colors 2-12, value_colors, is_shared);
    `projects.palette_id`, `dashboards.palette_id` / `value_colors` (SET NULL; migration 0023).
    API `app/api/palettes.py`: `/api/palettes` (Editors of the project; shared ones: admins;
    unsharing clears other projects' references; `/check`, `/import`, `/{id}/export` =
    `{format: "vita-palette", version: 1, ...}`) and `/api/projects/{id}/palette` (GET viewers,
    PUT editors). `DashboardOut.palette` and `RenderOut.palette` carry the effective colors, so
    viewers, share links and report renders never list palettes. Activity object "palette".
  - Reports and alerts (Part 19): `app/schedules/` (no FastAPI routes) + `app/api/schedules.py`
    (`/api/schedules`). Tables `schedules` (kind report / alert; target dashboard / chart /
    connection + SQL; recipient user ids + outside emails; frequency every (minutes, alerts) /
    daily / weekly (1 = Monday) / monthly (31 = last day) at a local `time_of_day` in `timezone`;
    `options`; `next_run_at` UTC; `owner_id` = runs as; `stopped_reason`; alert state) and
    `schedule_runs` (sent / failed / checked / running, message, value). `timing.py` (pure,
    zoneinfo: local time kept across DST). **Never send from the web workers**: the `scheduler`
    compose service (`python -m app.scheduler`, dev and prod) polls every
    `VITA_SCHEDULER_POLL_SECONDS`; `runner.claim_next` locks one due row `FOR UPDATE SKIP LOCKED`,
    sets the next run after *now* (missed runs = one run) and commits the claim before running.
    A run checks its owner is still an active Editor+ of the project, else it **stops** with a
    reason (Resume = run as the resumer; saving also takes it over); recipients must still be
    members (else left out, said in the run message); outside addresses only while the admin
    setting `outside_emails` is on. Reports run each chart with `run_chart_data` (fresh, the
    dashboard's default filters, `report_query` = the browser's `chartRequests` main query) →
    CSV attachments (10 MB total) + a link (`VITA_PUBLIC_URL`). Alerts: big number / gauge charts
    (first numeric cell) or SQL via `run_query` (first cell); email once on trigger, quiet while
    triggered, optional back-to-normal email, `cooldown_minutes` after an email. "Send now"
    (`POST /{id}/run`, 202) only **queues** a run (`status` queued, `requested_by`): the
    scheduler claims queued runs first (`claim_queued`, SKIP LOCKED). Viewers list only schedules sent to them;
    `/recipients?project_id=` (Editors) for the picker. Email: `mailer.py` (SMTP_* only from
    .env; `get_mailer()` / `set_mailer()`); `/api/settings/email` (status, never the password)
    and `/email/test` (admins). **Tests never send email**: conftest's autouse `mail` fixture
    (FakeMailer: `.sent`, `.fail`) and smtplib refusing to connect. Activity: object
    "schedule", actions created / changed / deleted / paused / resumed / sent ("Vita" for timed
    sends). Frontend: `api/schedules.ts`, `schedules/ScheduleDialog.tsx` + pure
    `scheduleForm.ts`, `pages/ReportsPage.tsx` (`/reports`, lazy; viewers see it too), "Schedule
    report" on dashboards and charts, "Set alert" on big number / gauge charts, the email card
    and "Allow sending to outside emails" on the Users page.
    Round 2 (emails): `email_html.py` (`Design` / `Section` → `render_html` (tables, inline
    styles, the light theme's colors copied from tokens.css: keep them in step, Urbanist then
    system fonts, no web fonts) + `render_text` (always sent too)); header (name, target, time in
    the schedule's zone), footer ("Open in Vita", who set it up, how to stop). `numbers.py` ports
    the chart number formats (numeral.js formats, `display.formats` specs, saved metric formats;
    `ChartFormats`, `plural`). Report `options.format`: images (big number / gauge = the value,
    table = first 10 rows + "+N more rows", other charts = a PNG, `InlineImage` → `cid:` related
    parts) / pdf (the dashboard laid out) / csv (data only; `include_csv` = also attach CSV). A
    chart that fails (query or image) is said in its place and in the run message; the rest is
    sent (all failed = run failed). Past `VITA_EMAIL_MAX_MB` images / the PDF are dropped for
    that run (said in the email and the run). Alerts: current value (chart format), condition,
    previous value, time, the chart's image. **Rendering** (`render.py`, `browser.py`,
    `api/render.py`): Playwright + Chromium headless shell only in the scheduler image
    (`backend/Dockerfile` targets `web` / `scheduler`; `requirements-render.txt`; mypy ignores
    `playwright.*`). Per run a `render_tokens` row (SHA-256 only, `TOKEN_TTL` 10 min, the run's
    chart ids, owner, project; ended when the run ends); the browser opens the frontend's
    `/render/:token` (`VITA_RENDER_URL`; Vite `allowedHosts: ["frontend"]`, prod nginx `web`),
    and Playwright forwards the page's `/internal/render/*` calls to the backend
    (`VITA_INTERNAL_API_URL`) adding `X-Vita-Render` (HMAC of VITA_SECRET_KEY). `/internal` is not
    under `/api` (not proxied; no `require_user`, like share links): `POST /{token}/open` once
    (410 used / expired / unknown, 403 owner lost Editor) → bundle + session key;
    `/session/{key}/chart-data|time-extent|values` for the run's charts / datasets only, fresh
    (cache_ttl 0). Light theme, reduced motion (no animation), 600×320 CSS px at 2x, per-chart
    timeout `VITA_RENDER_CHART_TIMEOUT_SECONDS` (`data-render-state` ready / error). **Tests never
    start Chromium**: conftest's autouse `renderer` (FakeRenderer: `.jobs`, `.fail`, `.error`,
    `.image`). Frontend: `pages/RenderPage.tsx` (lazy, before the login gate; share mode with
    `base` = the session, `openRender` opens a token once even under StrictMode), the dialog's
    "What to send" and "Add email" (admins → `/users?edit=<id>`), Reports page follow-ups after
    "Send now".
  - Projects (Part 14): `app/api/projects.py` (`/api/projects`: list with counts, create,
    rename, `DELETE ?confirm=<exact name>` deletes everything in it and drops its uploaded
    tables (after the commit) unless another project's dataset reads them;
    `PUT|DELETE /{id}/setup-draft`: the unfinished wizard as JSON, never passwords).
    Connections (NULL only for the built-in Uploads one, shared), uploads, datasets, saved
    queries, charts and dashboards have `project_id` (migration 0014 moved everything into
    "My workspace"); names are unique **per project**. Lists take `?project_id=`. Creating
    without one uses the owner's project (a chart: its dataset's) or `default_project_id`
    (the oldest; "My workspace" is created if none). `resolve_project` / `same_project`
    keep references inside a project: datasets only on their project's connections, charts
    only on their project's datasets, dashboards only with their project's charts (400).
  - Dashboards: `app/api/dashboards.py` (`/api/dashboards`: list/get/create/update/delete,
    `/{id}/duplicate`, `/{id}/charts` appends a chart tile). `layout` JSON (schema in
    `app/schemas/dashboards.py`: 24-column grid, 14px rows, chart / text tiles; geometry and
    the 12→24 rescale in `app/dashboard_grid.py`, migration 0010 doubled x/y/w/h so old
    dashboards keep their exact pixels) is the source of truth; `cache_ttl` (null = each
    chart's own) applies to every tile;
    `dashboard_charts` is rebuilt from it on every save (chart_id FK RESTRICT), so deleting a
    used chart returns 409 "used by N dashboards" and the DB blocks it too. Dashboard endpoints
    never query user DBs: the frontend loads each tile via `/api/charts/{id}` + `/api/chart-data`.
  - Login: `app/auth.py` (argon2 hashing, sessions, failed-login throttling; no FastAPI) and
    `app/api/auth.py` (`/api/auth/login|logout|me|password`, `require_user`). Every router
    except health and auth is included with `dependencies=[Depends(require_user)]` in
    `app/main.py`: **new routers must be added there the same way**
    (`tests/test_auth.py` checks every /api route). Session cookie `vita_session` holds a
    random token; the DB stores only its SHA-256. Throttling state is in the DB
    (`login_failures`) so it works across workers. The admin user is created on startup from
    `VITA_ADMIN_*` and never overwritten (`python -m app.reset_password` for that).
    Tests: `client` is logged in, `anon_client` is not (they are the **same** TestClient: once
    `client` logs in, `anon_client` is logged in too; log out to test 401s). argon2 uses cheap
    params in tests. New tables must be added to the TRUNCATE in `tests/conftest.py`.
  - File uploads: `app/uploads/` + `app/api/uploads.py` (`/api/uploads`).
    `bootstrap.py` creates at startup (idempotent, advisory lock; `VITA_UPLOADS_ON_STARTUP`)
    the database `vita_uploads` (`VITA_UPLOADS_DB`) on the metadata Postgres server, **one
    schema `project_<id>` per project with its own role `<db>_p<id>`** (Part 18: CONNECT +
    USAGE / SELECT on that schema only, read-only, search_path = it; `ensure_project_space`,
    lazy and cached in `_ready`; `project_details`; `drop_project_space` when the project is
    deleted), the old schema `uploads` (empty: `migrate_shared_tables` moved its tables to the
    projects using them at startup, copies for a second project, and rewrote `uploads.`
    qualifiers in SQL datasets / saved queries), the role `<db>_reader` (CONNECT only, reads
    nothing) and `<db>_writer` (CREATE in the project schemas, owns its tables), revokes PUBLIC's CONNECT on
    both databases, and the built-in connection "Uploads" (`connections.builtin = "uploads"`,
    reader role; the API refuses to edit / delete it). Role passwords are an HMAC of
    VITA_SECRET_KEY, set again at every start. **Writes only through the writer's own psycopg
    connection** (`importer.py`: CREATE TABLE + COPY FROM STDIN, names as `sql.Identifier`),
    never through run_query; reads go through run_query like any connection.
    Flow: `POST /api/uploads` takes the **raw body** (X-File-Name header; an async endpoint
    only to stream to disk and stop at `VITA_UPLOAD_MAX_MB`), stores it under a random token
    (`files.py`, `VITA_UPLOAD_DIR`; deleted after import, on cancel, or after an hour), and
    returns the preview; `/{id}/preview` re-reads with options; `/{id}/import` starts a
    background task (progress in the `uploads` row, so any worker can answer `GET /{id}`),
    then a table dataset (columns synced, the first date column as time). The `uploads` table
    is the record: file, table, columns, rows, mode, bad values, warnings, user, dates.
    Reading (`reading.py`, csv module, streaming): encoding (BOM / strict UTF-8 /
    Windows-1252 if 0x80-0x9F / Latin-1), delimiter (, ; tab |), header, skip rows. Types
    (`types.py`: one parser for guessing, preview and import): text / integer / decimal /
    date / datetime / boolean; decimal comma and thousands separators (`detect_number_format`);
    dates: day/month order from values > 12, **ambiguous orders are never guessed** (a blocking
    problem until the user picks). Values that don't fit become NULL and are reported, or stop
    the import (`on_error: "stop"`). `preview.py` reports problems (misfits, garbled text,
    one giant column, ragged rows, ambiguous dates, no rows, too many columns): they open the
    adjust panel. Names: `names.py` (accents stripped, reserved words get "_", duplicates
    _2). Limits: `VITA_UPLOAD_MAX_ROWS`, `VITA_UPLOAD_MAX_COLUMNS`. **Every** test uses the
    database `vita_uploads_test` (conftest: deleting a project in any test drops its schema;
    pointed at the real one, tests dropped real uploads once) (`uploads_db` fixture in
    tests/test_uploads.py resets it); startup doesn't
    create the Uploads connection in tests (`no_uploads_on_startup` in conftest).
    Part 13 guessing: names like zip / postal / phone / code (`is_code_name`) and values
    with leading zeros stay text; id-named columns are text only when their values are;
    integers all in 1900-2100 report `years` ("name" when the name says year too). Words
    like N/A in non-text columns are counted (`null_words`) and reported in `bad_values`
    with `kind: "null_word"` (never a stop on error).
    Excel (`excel.py`, openpyxl read-only, opened from a file handle: stored uploads have no
    .xlsx extension): .xlsx only (old .xls / other zips → 415); the zip is checked before
    opening (`check_zip`: entries, total size, ratio); **formulas are never evaluated** (the
    cached value, else the formula as text: two workbooks, `data_only` True / False); cells
    become the same text the CSV reader gives (`cell_text`), so one set of parsers serves
    both; the first sheet with data is detected, `options.sheet` picks another. `open_source`
    (preview.py) is the one entry for both formats; text checks (garbled, one column) are CSV
    only. Replace / Append: `POST /api/uploads?dataset_id=&mode=replace|append` (a table
    dataset on the Uploads connection only); the preview matches file columns to the table's
    by name, case-insensitive (`_match_target`: matched keep the table's name and type,
    `locked`); missing columns block (`columns_mismatch`, `missing_columns`); extra columns
    block an append (a fresh guess leaves them out) and are added on replace. Replace fills
    `<table>__new` then DROP + RENAME in one transaction (same table name: labels, metrics,
    charts keep working); afterwards `_refresh_dataset` merges the columns and bumps the
    Uploads connection's `updated_at` (chart cache key). Datasets: `is_upload`, and
    `upload_source` (`app/uploads/datasets.py`: latest file, rows = last create / replace +
    appends after, history). `DELETE /api/datasets/{id}?drop_table=true` also drops the table
    (writer role; dropped before the commit, so a failed drop keeps the dataset), 409 while
    other datasets read it (table datasets on it, SQL datasets on Uploads naming it).
    Startup gives tables not owned by the writer back to it and re-grants each project role
    (restored backups come back owned by the admin).
  - Time columns that aren't dates (Part 13): `app/datasets/timecols.py`. A temporal
    column's `time_kind`: None (date / datetime), `year_number` (2006 → 2006-01-01: Postgres
    make_date, MySQL MAKEDATE; only the year grain), `text_date` (`text_date_format`
    ymd / dmy / mdy, - / . separators) or `pending`. **Every** use of a time column in SQL
    goes through `time_value(col, db_type)` (buckets, time parts, ranges, the rows probe,
    time extent); its expressions never raise on bad values (CASE-guarded, NULL instead).
    `pending` = number / text columns marked temporal before Part 13: checked lazily by
    `ensure_time_columns` (api/datasets.py: dataset page, Sync, preview, time extent, chart
    data), **never at startup** (no user-DB queries at startup, ever); results become
    dataset `notes` (dismissable, `DELETE /api/datasets/{id}/notes/{note_id}`). Marking a
    column temporal (`_time_kinds` in the update) is only for dates, numbers that are all
    years (1000-9999, checked by a query) and text that parses (counted failures → a note).
    Detection (upload, create, Sync; `merge_columns(..., stats)` with `number_stats`): a
    year-like name (`is_year_name`) + whole numbers 1900-2100 → a year time column; values
    alone → `looks_like_years` (the Columns tab suggests it). `is_identifier` (names like
    id / row_id / postal_code / rank): not offered for SUM / AVG.
    Charts: `TimeSpec.grain` may be `"raw"` (every time value, no bucket); line / area take
    a dimension x axis like bar (ordered by the dimension). `SqlMetric` (`{sql, label,
    number_format}`) is a third metric kind: `parse_metric_expression` checks (like saved
    metrics); `usage.sql_columns` protects the columns it names. `ChartOut.dashboards`
    (single-chart responses). `POST /api/dashboards/{id}/charts` uses
    `dashboard_grid.first_free_spot`. `dashboard_grid.compact_vertical` is react-grid-
    layout's vertical compaction ported step for step (migration 0013 stored every layout
    compacted once: tiles are placed freely since, so old dashboards keep their look;
    `frontend/scripts/rgl-compact-check.mjs` prints RGL's own results to compare).
  - Dashboard filters (Part 15): `app/charts/dashboard_filters.py`. `dashboards.filters` (JSON list
    of `DashboardFilterDef`: id, kind time / values / range, column, values filters' `dataset_id`,
    `targets` = chart ids or null = every chart with that column, `default`, `depends_on`) and
    `cross_filtering` (bool). Chart-data takes `dashboard_filters` (the frontend sends only those
    targeting the chart); `merge_dashboard_filters` puts them into the ChartQuery **before** the
    builder (time replaces the chart's own range on its own / the main time column; a time
    filter **with a column** (a time cross filter, Part 17) applies only to charts timed on that
    column or with no time spec, others are skipped; values =
    IN, null matches empty; range = >= / <=), skipping what the dataset can't take (missing /
    hidden column, wrong type); the response lists `dashboard_filters_applied`. The cache key
    follows (it hashes the SQL). `GET /api/datasets/{id}/values?column=&q=&filters=`: DISTINCT,
    1000 max, chart cache; `filters` (JSON) = the parents' current values (`values_sql`).
    A dataset used by a values filter can't be deleted (409 naming the dashboards).
  - Lint/types: `ruff check .`, `ruff format .`, `mypy .` (strict, pydantic plugin; config in
    `pyproject.toml`). sqlglot 30 type hints use `exp.Expr` (the base class), not
    `exp.Expression`.
- `frontend/` — Vite React TS app (`src/`, pages in `src/pages/`, typed API calls in
  `src/api/<area>.ts`, re-exported by `src/api.ts`; `request()` / `errorText()` / the current
  project in `src/api/http.ts`); dev server proxies `/api` to the backend. Routing: react-router.
  - SQL Lab = `src/pages/SqlLabPage.tsx` (lazy-loaded) + `src/sqllab/`:
    `SqlEditor.tsx` (Monaco, bundled locally via `monacoSetup.ts` — no CDN; one
    ref-counted SQL completion provider for language id `sql`). `monacoSetup.ts` must keep
    importing `edcore.main`: `editor.api` alone has no suggest widget/hover/find, so
    autocomplete silently does nothing (`monacoSetup.test.ts` uses real Monaco to guard this), `schemaCache.ts` (per-connection metadata cache — use it instead of
    calling browse endpoints directly), `ResultsPane.tsx` (TanStack Table + Virtual grid),
    `tabs.ts` (tab state, localStorage `vita.sqllab.tabs.v1`), pure helpers in
    `completion.ts` / `results.ts` (unit-tested). SQL Lab opens a new tab from router state
    `{ openTab }` (`src/datasets/sqlLabLink.ts`); "Open in SQL Lab" uses it.
  - Uploads: `src/pages/UploadPage.tsx` (lazy, `/datasets/upload`) + `src/uploads/`: pick or drop
    a file → preview (`PreviewTable`, bad cells dashed) → "Create dataset" → progress →
    the dataset (or a report of values left empty). `AdjustPanel` ("Adjust how the file is
    read") opens by itself on a new set of problems; read options re-guess the columns
    (`withReadOption` sets `columns: null`), column type / ignore / date order re-read with
    the columns, names don't re-read. `fileDrop.ts`: `useFileDrop` (drop anywhere on the
    Datasets page, overlay) and the picked file handed to the upload page. The file goes up
    with XHR (`uploadFile` in api.ts: upload progress). Ctrl+K has "Upload file"; the
    Connections list shows the built-in Uploads connection with a badge, no Edit / Delete.
    `?dataset=<id>&mode=replace|append` turns the page into Replace file / Append file (no
    name field, "Replace data" asks first, "Append rows"); locked columns can't change type
    or name, "new" / "not in the dataset" badges; Excel shows a sheet picker instead of the
    CSV options; "Reset to detected" (`sameReadOptions`). The dataset page shows
    `UploadSourcePanel` (file, rows, who / when, history, Replace / Append file) for upload
    datasets; `DeleteDatasetDialog` (Datasets list and dataset page) offers "Also delete its
    table" for them. The frontend is **not** Prettier-formatted: never run prettier on it.
  - Datasets: `src/pages/Dataset*Page.tsx` + `src/datasets/` (Columns/Metrics/Preview tabs,
    SQL Lab's "Save as dataset" dialog, `ValueLabelsDialog`). Preview reuses `ResultsPane`.
  - Charts: `src/pages/ChartsPage.tsx`, `ChartEditorPage.tsx` (lazy-loaded with ECharts) +
    `src/charts/`. Pure, unit-tested logic: `model.ts` (editor state, `adaptToViz` when the
    chart type changes, `chartRequests`: a big number with trend sends two queries — the
    total without grain and the trend line), `options.ts` (pivot rows into series, ECharts
    options), `format.ts` (numeral.js formats like "0,0.00" / "0.0%", bucket labels by grain,
    NULL → "(empty)"; numbers may arrive as strings). `EChart.tsx` imports only the ECharts
    parts it uses (bundled, no CDN; bar, line, pie, treemap, funnel, gauge, title for the donut
    center, mark areas) and resizes with its container at most once per animation frame; page
    tests mock it. Canvas can't read CSS variables: ChartView resolves the series palette and
    `DrawContext.tokens` (text, border, danger / warning (ochre) / success, accent, surface)
    with `cssVar`, so charts never hold literal colors.
    Chart types: 15. Names in `vizTypes.ts` (tiny: the charts list and "Add chart"
    are in the main bundle); the gallery (`ChartTypePicker.tsx` + `VizThumb.tsx` static SVGs
    in theme colors, groups / descriptions / search in `vizGallery.ts`) is editor-only.
    Never import `model.ts` from a main-bundle page. `adaptToViz` keeps what fits;
    `switchReport` says what carried over and what didn't, `missingFor` what still needs
    setting (shown under the picker). Area and combo go through `cartesianLayout` (area:
    not stacked / stacked / 100% via `shares`, incomplete periods as a shaded band; combo:
    `comboSeries` bar/line + left/right axis per metric). Treemap / funnel / gauge options in
    `moreCharts.ts` (treemap outer boxes show their true value from a second query, like the
    donut total: `chartRequests` → `total` + `totalViz`; labels pick a readable token color
    with `readableOn`; funnel labels sit beside the steps). Pivot layout is pure
    (`pivotTable.ts`: header rows, groups, SQL totals, collapse, 50-column cap, heat levels
    `--heat-1..5`; date-bucket headers / rows of incomplete periods are dashed + italic with
    a footnote) + `PivotTable.tsx`. Gauge and big number show "-" + the hint with no rows.
    `dimensions.ts`: "column@part" refs (`splitDim`, labels "Mon" / "08:00" / "Mar 2026",
    `dimensionOptions` for pickers); `columnLabel` / `dimensionLabel` understand them.
    Heatmap / scatter / histogram options in `distribution.ts` (heatmap axes: every value
    of a time part, Monday first, else sorted; incomplete date buckets dashed; continuous
    color scale `scaleColors` = `--heat-2` tint → the two olives by contrast, empty cells and
    countries without data stay the card color; scatter keeps 9 colors + "Other"; histogram
    fills empty bins and says how many rows had no value). ChartView's `coverageFor` gives
    heatmaps and pivots the time extent of their first bucketed column.
    World map: `geo/WorldMapView.tsx` is lazy and loads `geo/world.json` (Natural Earth
    1:110m via world-atlas, no Antarctica, antimeridian stitched; ~55 kB gzipped, its own
    chunk) and registers it once. `geo/countryMatch.ts` matches ISO-2 / ISO-3 / names
    (accents, case, punctuation, "the" ignored) using `geo/countries.ts` (generated) and
    `geo/countryAliases.ts` (hand-written: add aliases there). Dataset value labels apply
    first, so the editor's "N values couldn't be matched" notice can be fixed with them.
    `scripts/build-world.mjs` regenerates world.json / countries.ts from dev-only packages
    (world-atlas, topojson-client, i18n-iso-countries).
    Side panel tabs: **Data** (`ChartControls.tsx`: what to query, debounced auto-update, cache
    setting) and **Customize** (`CustomizePanel.tsx`: the look, stored in `display`).
    The Data panel (Part 13): sections in the order people think — What to measure, Break it
    down by, Over time, Filter, Sort & limit (a folded `<details>`, advanced options under
    "More options") — only those the chart type uses, each with a one-line hint while empty
    (`editorSections.ts`, pure: `sectionsFor`, `emptyHint`, `dropColumn` = what dropping a
    column on a section does, `targetsFor`). `ColumnPalette.tsx`: the dataset's columns
    (search, type icons from `columnKinds.ts`), draggable (`COLUMN_MIME`) and an "Add to…"
    menu (the keyboard way). Metrics: Simple or Custom SQL (`SqlMetricEditor.tsx`, column
    autocomplete in `sqlMetric.ts`, Validate via the metric validate endpoint, "Save to
    dataset" turns it into a saved metric). Customize groups: Labels & numbers, Colors, Axes
    & legend, Layout. Conditional colors (`colorRules.ts`): `display.color_rules` (above /
    below a value → success / danger / warning; first match wins; "Positive / negative" in
    one click; the big number's older `color_below` / `color_above` read as rules) on bars,
    points, slices, boxes, steps, table and pivot cells, the big number (not heatmap / world
    map / gauge: they have scales or bands); a colored value always shows its value with ▲ /
    ▼. `display.series_colors` (series / slice name → palette index). Big number position:
    `display.align` / `valign` (classes `big-number-h-*` / `big-number-v-*`, centered by
    default, hero tiles too). Saving: `charts/SaveChartDialog.tsx` (name, and optionally a
    dashboard: search existing or type a new name); the chart is saved first, then placed;
    toasts can carry an action (`toast.success(msg, {label, onClick})`, "Open dashboard").
    Query errors everywhere use `components/QueryErrorAlert.tsx` (`QueryErrorBody`: title,
    hint, "Details" with the raw error; helpers in `components/queryError.ts`). The editor
    checks the time column before running (`timeColumnProblem` in model.ts; year numbers
    have only the Year grain: `grainAllowed`, `YEARS_ONLY_HINT`).
    `display.ts`: per-metric `FormatSpec` (chart format beats the metric's own; works for
    ad-hoc metrics), `unavailableOptions` (options that don't apply → disabled + hint),
    `drawState` (draw a loaded result with the **current** look: look options never query;
    only `mode`, `show_trend`, `compare_previous`, `donut` change data), previous-period
    ranges, incomplete first/last buckets (dotted line / lighter dashed bar; needs the time
    extent, cached in `extentCache.ts`), `planLabels` (never hide category labels silently:
    rotate ≤45°, cut with "…", say so and suggest horizontal bars). `load.ts`: `dataKey` (what
    needs a new query) and `loadChartData` (main + trend + previous period + donut total,
    cache options) for the editor and tiles alike. Value labels via `dimensionLabel` (model.ts).
    Results are drawn with the chart state they were made for (no stale result drawn as a
    different chart type). Saved charts store their time column explicitly.
    Unsaved changes: `components/useUnsavedChanges.ts` (`useBlocker` + `beforeunload`;
    `dirtyRef.current = false` right before navigating after a save) + `UnsavedChangesDialog`
    (Save / Discard / Stay) — used by the chart editor and the dashboard editor.
  - Dashboards: `src/pages/Dashboard(s)Page.tsx` (DashboardPage lazy-loaded) + `src/dashboards/`.
    Each `ChartTile` loads on its own through a per-page `RequestQueue` (4 at a time, tiles on
    screen first) and a shared `DatasetCache`; errors stay inside the tile (plus an error
    boundary). The first load of a tile may use the chart-data cache; every reload (Refresh,
    Refresh all, auto-refresh, Retry) passes `refresh`. `DashboardGrid.tsx` wraps
    react-grid-layout v2 (page tests mock it; `DashboardGrid.test.tsx` drives the real one):
    tiles are placed freely (Part 13): no forced compaction; `compactor.ts` pushes tiles that
    overlap down (cascading) and never up, the tile being dragged / resized keeping its
    place; "Tidy up" (`gridTidy.ts`) compacts on demand with RGL's own vertical compactor.
    Dropped into a gap, a tile fills it (`layout.ts` `fitToGap`: bounded below, within its
    minimum size, only when it moved); the dashed placeholder shows that size during the drag
    (onDrag sets it), onDragStop sets the final item. jsdom can't simulate RGL drags (no
    layout): `freePlacement.test.tsx` drives the grid's callbacks and RGL's `moveElement`.
    24 columns, resize from all 8 handles (`RESIZE_HANDLES`), minimum size per chart type
    (gauge 4×8, pivot 8×10, treemap / funnel / heatmap / scatter 6×12, world map 8×14, ...)
    (`minTileSize`); handles are hidden outside edit mode. Text tiles
    are markdown rendered by `markdown.ts` (marked + DOMPurify — always sanitize). Pure helpers
    in `layout.ts`. Narrow screens stack tiles (view mode). The router is a data router
    (`createBrowserRouter` in `main.tsx`) so pages can use `useBlocker`; tests of pages that
    use it need `createMemoryRouter`. "Edit chart" links to `/charts/:id?dashboard=<id>`.
  - Dashboard filters (Part 15): `dashboards/filters.ts` (pure: URL `f_<id>` = a value that
    differs from the default, `xf` = cross filters; targeting `targetsChart` / `filtersForChart`;
    `tileFilterStatus` from the response's applied ids; `parentFilters`; `toggleCross` /
    `crossFiltersFor`: a tile never gets its own cross filter), `FilterBar.tsx` (pills + panels,
    Reset / Save as default, cross chips), `FilterDialog.tsx` (edit mode). Tiles reload debounced
    (`FILTER_DEBOUNCE_MS`) and may use the cache. Cross-filtering: `ChartView onSelect` gets a
    `CrossSelection` (`charts/crossSelect.ts`: plain columns by value; date buckets "col@month"
    and time-axis points (`timeSelection`) as a `period` {start, end inclusive, grain}; never
    time parts) from bar / line / area / combo categories (`cartesianLayout().categories`), pie
    slices (`raw`), treemap boxes (`rawPath`, no zoom then), map countries (`countryRawValues`),
    grouped table rows and pivot cells (`PivotRow.path` / `PivotColumn.path`); `EChart
    onItemClick`. A period becomes a kind "time" filter with its column (`crossFiltersFor`,
    custom range; chip "order_date: Mar 2026").
    Bar / combo / line / area x axes also offer time parts ("col@day_of_week" / hour_of_day /
    month_of_year, `XAxisSelect`), drawn in natural order (Monday first) unless a bar sort is set.
  - Browse (`src/pages/BrowsePage.tsx`): List or Diagram view (`vita.browse.view`). The
    diagram (`src/browse/SchemaDiagram.tsx`, lazy, with dagre — keep both out of the main
    bundle) lays one schema out with `diagramLayout.ts` (pure: dagre layout, search,
    neighbors, identifier quoting); pan/zoom/glide are CSS transforms (reduced motion: none).
    A schema with **no** declared foreign keys gets suggested links (`withSuggestedLinks` /
    `suggestLinks`: customer_id / CustomerID → customer(s|es|ies).id or its single PK; never
    a table to itself), `suggested: true` (frontend only): dashed, labeled "suggested", a note.
    Preview runs `SELECT * … LIMIT 20` through `/api/query`; "Open in SQL Lab" uses router state.
  - Connection tests show `TestResultMessage` (a "Connected" check, or `ErrorAlert`).
  - Projects (Part 14): `/` = `HomePage` (folders), `/projects/:id` = `ProjectPage`
    (dashboards + data, rename, delete by typing the name). Every page also lives under
    `/projects/:id/...` (`pageRoutes(prefix)` in App.tsx; the old top-level URLs still work
    and show every project's items). `projects/ProjectProvider` (from the URL) calls
    `setCurrentProject`: api.ts then adds `project_id` to lists and creates; **links use
    `projectPath("/charts")`** (projects/paths.ts) so they stay in the project. The rail and
    `Breadcrumbs` follow the project; pages set the last crumb with `useCrumbTitle`.
    Setup wizard (`pages/SetupPage.tsx` + `src/setup/`): `/projects/:id/setup` = Connect
    data (a tested connection, or an upload: `UploadPage embedded`) → Explore (tables,
    columns, Time / Group by marks, relations) → Query (`starterSql.ts`: the picked table
    joined along foreign keys; Run; "Save this as a dataset", marks applied by
    `datasetFromQuery.ts`) → Chart = the chart editor with `?setup=1` (saving makes the chart
    and a new "Overview" dashboard, clears the draft, opens it). The draft is saved on each
    Continue and with "Save as draft". A dashboard's "Add a chart"
    (`/dashboards/:id/add-chart`): a dataset or new SQL, then the editor with
    `?target=<id>` (first free spot). `SaveChartDialog placement` shows the fixed target.
  - Roles in the UI (Part 18): `projects/roles.ts` `useRole()` (the project's `role` from
    /api/projects; null while loading; outside a project admins are owners) and `atLeast`.
    Viewers: the sidebar shows only Dashboards; no Edit / Add a chart / New dashboard, no
    "Edit chart" / "View SQL" in tiles; Connections' Add / Edit / Delete are owners'. Tiles send
    `tile: {chartId, dashboardId}` (CacheOptions) and the filter bar `dashboardId`.
    `pages/UsersPage.tsx` (/users, account menu "Users" for admins), `projects/MembersPanel.tsx`
    (owners, on the project page), `auth/ForcePasswordChange.tsx` (shown instead of the shell
    while `must_change_password`), `auth/ProfileDialog.tsx` ("Your name").
    Round 2: `api/sharing.ts` (settings, shares, activity, `openShared`). `/s/:token` =
    `pages/SharedDashboardPage.tsx`, before the login gate in App: it opens the link, which puts
    the API in **share mode** (`http.ts` `setSharedItems`: `getChart` / `getDataset` /
    `getDashboard` from the link's bundle, chart data / values / time extent via
    `/api/shared/<token>`, no 401 redirect, no cancel), then renders `DashboardPage sharedId`
    (`useRole()` is "viewer" while a link is open; closing the page ends share mode).
    `dashboards/ShareDialog.tsx` (Editors: members or public, expiry, copy, turn off),
    `projects/ActivityPanel.tsx` (owners; lines from `activity.ts` `describe`), the Users page
    settings card, HomePage hides "New project" unless allowed. SQL Lab sends `project_id`;
    browse calls use `withProject` and `schemaCache` is keyed by connection + project.
  - App shell (`App.tsx`): login gate (`auth/`: `AuthProvider` in `AuthContext.tsx`,
    `useAuth`/`safeNext` in `auth.ts`). Any API 401 fires `UNAUTHORIZED_EVENT` (api.ts) and
    sends the user to `/login?next=…`. Routes are wrapped in an `ErrorBoundary` keyed by path.
    `src/shell/`: `Rail` (72px icon rail, bottom bar on phones; theme toggle + account menu),
    `PageHeader` (eyebrow, title, search capsule, actions — use it on every page),
    `CommandPaletteHost` (Ctrl/Cmd+K; lazy-loads `CommandPalette`, cmdk).
  - Datasets (Part 13): the Columns tab shows "year (number)", a text date's format picker,
    "Looks like years, use as time?", and an identifier switch; the dataset page shows
    `notes`. The upload preview shows dates as "9 Nov 2013" (title: the file's text) with
    the detected format ("Day first: DD-MM-YYYY", a select) in the column header, and N/A
    counts / "years: a time column" notes (`uploads/uploads.ts` `readableDate`).
  - Shared UI: `components/toast.ts` (`toast.success/error/info` from anywhere; one
    `<Toaster />` (Radix Toast) in the shell; use it for saves, deletes and errors),
    `ConfirmDialog` (Radix AlertDialog; never `window.confirm`/`alert`), `Modal` from
    `components/ui/dialog.tsx` for every other dialog, `EmptyState` (the still bars, an
    invitation title, one line, one action), `GrowLoader` (`components/GrowLoader.tsx`: the
    Grow bars + label for every loading state; `size="sm"` in tiles / buttons; `StillBars`), `usePageTitle("…")` in every page (tab title "X · Vita"). Primitives in
    `components/ui/` (Button, Input, Select, Dialog, AlertDialog, DropdownMenu, Tabs, Tooltip,
    Skeleton, ErrorAlert); class recipes in `ui/variants.ts`; `cn()` in `lib/cn.ts`.
  - Client palettes (Part 20 round 2): `charts/PaletteContext.ts` (the API's EffectivePalette,
    provided by DashboardPage (share links too), RenderPage and the chart editor via
    `palettes/useEditorPalette.ts`: the `?dashboard=` / `?target=` dashboard's, else the
    project's); ChartView's `useDrawColors` → `resolveEffective` (charts/palette.ts): no colors =
    Vita tokens; client colors per theme, filled by `expandColors` (shades / tints in LCh, same
    hue, up to min(3N, 12)), then gray "Other" (`paletteSize` in options.ts sets the fold and
    slot counts); `values` = fixed colors, lowercased, dark mode gets `darkVersion`.
    `pickSeriesColor(display, name, slot, colors, resolved)`: fixed value color > the user's
    pick > the slot. The color memory's scope starts with the palette's key. UI:
    `palettes/ChartColorsPanel.tsx` (project page, Editors: default, list, New / Import /
    Export / Delete), `PaletteEditor.tsx` (lazy; pickers, dark "Auto", warnings, Suggest a
    better order, `PalettePreview`: SVG bar / line / pie in `data-theme` islands — tokens.css
    has `:root, [data-theme="light"]` for that), `DashboardColorsDialog.tsx` (dashboard
    "Colors", saved through `saveSettings`). A palette's colors are data (inline styles), not
    tokens.
  - Theme: `src/theme/theme.ts` (light / dark / system, localStorage `vita.theme` in try/catch,
    `data-theme` on <html>). `index.html` repeats the logic inline so there is no flash; keep
    them in sync. ECharts themes come from the tokens at runtime (`charts/echartsTheme.ts`,
    `EChart` rebuilds on theme change); Monaco themes too (`sqllab/monacoTheme.ts`: `vs` / `vs-dark`
    base on the card color, needs the `*.sql` token rules because the bases have their own).
  - Contrast: `npm run check:contrast` (`scripts/contrast.mjs`) checks every text/background
    token pair in both themes; add new pairs there when you add tokens. It also checks the
    8 chart series colors (`--series-1..8`) and `--series-other`: 3:1 on cards and CIEDE2000
    ≥ 15 between any two (≥ 18 for neighbors), checked on the card of each theme (the "paper
    (light)" / "paper (dark)" themes of the script); `KNOWN_CLOSE` lists the fixed palette's
    pairs under the minimum (reported, not failed). The first is clay. Pivot heat cells
    (`--heat-1..5`, an ember tint) keep `--text` at 4.5:1+.
  - Lint: `npm run lint` (ESLint flat config `eslint.config.js`, type-aware, max 0 warnings).
  - Tests: Vitest + Testing Library (`*.test.ts(x)` next to the code, setup in
    `src/test/setup.ts`). Monaco is mocked with a textarea in page tests.
    Radix menus open from the keyboard in tests (`keyDown Enter` on the trigger), not `click`;
    jsdom stubs (ResizeObserver, scrollIntoView, layout sizes) live in `setup.ts`.
    Radix Tabs switch on `mouseDown`, not `click`. CSS imports are empty under Vitest: read a
    stylesheet with `test/readSource.ts`. Don't import fixtures from a `*.test.ts` file (its
    tests would run twice); put them in a `testData.ts`.
    Waits end on events, not timers (Part 17): the chart editor's first load runs at once and
    `setup.ts` sets `autoUpdate.delayMs = 0` (charts/autoUpdate.ts; 600 ms in the app); lazy
    chunks a test needs (the world map: `geo/loadWorld.ts`) are loaded in `beforeAll`, never
    raced with a shorter `findBy` timeout.
- `sampledb/init/` — seed SQL for the demo database (`sales` schema: customers, products,
  orders, order_items, view order_totals; ~2 years of orders, deterministic).
- `docker-compose.yml` — `db` (Vita metadata), `sampledb` (demo data), `backend`, `scheduler`
  (reports and alerts; its image adds headless Chromium), `mailpit` (dev mail catcher: SMTP 1025, inbox 8025), `frontend`.
  Every published port is bound to `127.0.0.1` only; keep it that way.
- `docker-compose.prod.yml` — production (project name `vita-prod`, separate data): nginx
  (`frontend/Dockerfile.prod`, `frontend/nginx.conf`, proxies `/api`) on 127.0.0.1:8080,
  backend without reload (`INSTALL_DEV=false`, migrations then `--workers`, `--proxy-headers`),
  `sampledb` only with `--profile demo`. Use a list-form `command:` (folded YAML broke args).
- `scripts/backup.sh` / `scripts/restore.sh` — pg_dump / pg_restore of the metadata DB
  (`-f docker-compose.prod.yml` for prod), plus `<name>.uploads.dump` (every `project_<id>`
  schema and the old `uploads` one of the Uploads database, with grants, no owners) and
  `<name>.uploads.roles.sql` (the reader, writer and per-project roles, no passwords).
  Restore drops those schemas, recreates the roles, restores, then runs
  `python -m app.uploads.repair` (passwords from VITA_SECRET_KEY, CONNECT, grants, tables back
  to the writer). Overrides `VITA_BACKUP_METADATA_DB` / `VITA_UPLOADS_DB` (missing databases
  are created). `scripts/backup-roundtrip.sh` proves it on throwaway dev databases
  (`vita_roundtrip`, `vita_roundtrip_uploads`; restarts the dev backend once). Restore takes a safety backup first. Backups also
  need `VITA_SECRET_KEY`. `.sh` files must stay LF (`.gitattributes`).
- API endpoints are plain `def` (FastAPI runs them in a threadpool) so slow user queries don't
  block other requests. Don't make an endpoint `async def` if it does blocking DB calls
  (`tests/test_concurrency.py` guards this).

## Design (the Vita look; Parts 16 and 20)
Spec: `design/vita-design.md` (Part 16: tokens, motion, shell, components; its provenance note
names the licensed template it was studied from: re-implement, never copy its CSS / JS) and
`design/vita-type-proposals.html` (Part 20, wins where they differ: logo, type scale, Grow
loader, copy). Charcoal and
ember: warm neutral layers (page `--bg` → sidebar `--side` → card `--surface` → `--surface-2`
/ `--surface-3`; menus and dialogs `--surface-raised`), 1px hairlines, one ember accent.
Older looks: `design/projects-prototype.html` (Part 14, Ink / Paper / Clay), `design/*.dc.html`.
- **Colors only from tokens** (`frontend/src/styles/tokens.css`, hex or rgba() only: the
  contrast script parses them): CSS variables on `:root` (light) and `[data-theme="dark"]`.
  No literal colors in components or CSS; Tailwind's own palette is disabled, utilities map
  to tokens (`bg-surface`, `bg-surface-2`, `text-muted`, `text-text-2`, `border-border`,
  `text-accent-text`, `bg-inverse`…). Need a new color? Add a token in both themes + a
  contrast pair.
- **Ember** `--accent` is for the one primary action per screen (with `--primary-shadow`), the
  live dot, input focus and highlights; `--grad` (ember gradient) only for the brand mark and
  the active sidebar item. Text **on** ember is `--accent-fg`; ember text is `--accent-text`;
  `--accent-strong` is ember as large text / a mark on cards (big number decimals).
- **Inverted** (`--inverse-bg` / `--inverse-fg`, plus `--inverse-muted|danger|success|info|line`):
  tooltips, toasts, the selected segment of a segmented control (Tabs), selected list items,
  the chart tooltip.
- **Cards**: `--surface` + `--card-shadow` (top highlight, hairline, soft shadow; legacy CSS
  uses a 1px `--border` + the same shadow). `.paper` now only marks chart surfaces: charts
  read their colors with `paperVar` (lib/cssVar.ts), i.e. the card of the current theme
  (dashboard tiles are dark in dark mode). Chart series are per theme (`--series-1..8`).
- **Brand** (Part 20): `brand/Logo.tsx` (`VitaWordmark`: V, an I of three rising bars
  `--clay-1` / `--clay` / `--clay-3`, T, an A without crossbar and a low clay dot; letters in
  `currentColor`; `VitaMark`: the bars alone). Icons in `frontend/public/` (favicon.svg,
  16 / 32 PNG, apple-touch, 192 / 512 / maskable, `manifest.webmanifest`). The bars are the
  signature: logo, Grow loader, empty states, the email header — nowhere else.
- **Chart palette** (Part 20, `charts/palette.ts`, "the Vita palette"; `PALETTES` takes more
  in Round 2): 8 categorical colors per theme in a fixed order (clay first), a gray "Other"
  (`--series-other`), sequential = the clay ramp `--seq-1..5`, diverging = ink blue / gray /
  clay `--div-neg|mid|pos` (never red / green; used when values cross zero). Colors follow
  the value: `assignSlots(scope, names)` keeps a value's slot for the page session per scope
  (`colorScopeFor` in charts/palette.ts: palette + **the chart** (its id; `new:<dataset>` while unsaved) + series column; ChartView takes `chartId` from tiles, the editor and RenderPage), so filtering never repaints the rest and a chart gets the same colors wherever it is drawn (a dataset-wide scope let whichever chart drew first claim clay: `charts/colorConsistency.test.tsx`).
  One series = clay; over 8, `foldSeries` folds the smallest into "Other" (summed when the
  metric adds up). Status colors (danger / warning / success) are never series.
- **Errors never rely on color**: danger color + icon + the word "Error" (`ErrorAlert`, the
  `.alert-error` class, toasts).
- **Contrast**: text >= 4.5:1, large text (24px+) and UI parts >= 3:1. Focus ring = `--text`
  (2px, offset 2px); inputs focus with an ember hairline + `--accent-soft` ring.
- **Fonts** (bundled with @fontsource, no CDN; Part 20): Urbanist 500 (`--font-display`) for
  page titles, card titles, key figures and the email header; Inter 400 / 500 (`--font-ui`)
  for all UI, tables, axes, filters, buttons and body; JetBrains Mono (`--font-code`,
  `.font-code`, `code` / `pre`) only for SQL, Monaco, query text and results. `tabular-nums`
  on every number. Max weight 600; sentence case; no uppercase letter-spaced labels; tight
  tracking only from 28px. Type scale (tokens `--type-*`, classes `.page-title`,
  `.card-title`, `.key-figure`, `.body-copy`, `.meta`): page title 36/1.1 -0.02em, key figure
  32/1, card title 18/1.3, body 15/1.6, table 14/1.5, meta 12/1.4, code 13/1.6.
- **Loading** (Part 20): the Grow loader (three bars growing in turn, 1.8s; static bars with
  reduced motion) for pages, dashboards, tiles, the chart editor, filters and "Send now".
- **Copy** (Part 20): short and plain; no "!", no "successfully"; a change says what it
  compares to ("+12% vs Nov 2026": `comparedTo` in ChartView).
- **Shape**: cards 20px (`rounded-card`), dialogs 26px (`rounded-xl`), buttons 13px
  (`rounded-button`, 10 when small), inputs 12px (`rounded-control`), menus 16px
  (`rounded-menu`); pills (`rounded-pill`) only for status tags and badges.
- **Shell** (`shell/Rail.tsx`, `styles/shell.css`): a 248px sidebar (brand, Workspace /
  project groups, theme switch, account chip) with an ember pill sliding to the active item;
  the 84px icon rail between 768 and 1279px or when folded (`vita.sidebar.folded`, try/catch);
  a floating bar at the bottom on phones. Page CSS for Part 14 is in `styles/projects.css`
  (breadcrumbs, folders, project page) and `styles/setup.css` (wizard).
- **Motion**: GSAP 3.15 (core only), its settings in `motion/vita.ts`:
  `revealCards` (y 26, 0.8s expo.out), `revealRows` (y 8-12, 0.55s power3.out),
  `revealTiles` (y 40, ±2.5°, 95%, 0.85s back.out(1.4)), `revealGridItems` (the same for
  react-grid-layout tiles through `--enter-*` CSS variables: RGL owns their transform),
  `revealTitle` (PageHeader's letters: 115% + 6°, 0.85s power4.out, 0.022s apart),
  `press` (buttons spring back from 97% / icons from 70%), `countTo` (1.2s power3.out,
  `CountUp`), `slidePill` (the stretchy clip-path pill of the sidebar and the Tabs thumb:
  leading edge 0.36s power3.out, trailing 0.55s power3.inOut), `playIntro` (first paint:
  sidebar, items, pill, header, page) and `themeReveal` (circular view transition, 450ms).
  `motion/PageReveal.tsx` (wraps every page, keyed by path) reveals `.card` / `.stagger-item`
  / `.folder` / `.dash-card` / `tr.stagger-item` / `.tile-enter` when they mount (a
  MutationObserver, before paint; never replays on refresh). `motionOn()` is false under
  Vitest and with prefers-reduced-motion: tests see the final DOM (PageHeader renders plain
  text then). CSS keeps hovers (`.card-hover`: up 4px in 0.45s, back in 0.5s, power3.out),
  Radix dialogs / menus / toasts (`.anim-pop`: y -18 / scale .97, 0.45s back-out in; y -10,
  0.18s power2.in out) and skeleton shimmer. Tokens: `--ease-out` expo.out, `--ease-std`,
  `--ease-back`, `--ease-in`, `--ease-power3`. Charts: `charts/chartLook.ts` (applied in
  `EChart`) gives every series Vita's look and entrance (smooth 2.4px lines with a fading
  gradient area and a ringed hover dot, drawn in 1.2s; bars with 8/3px corners growing in
  1.1s expo.out staggered 0.5s/n after 0.2s; heatmap cells popping; morphs 0.9s
  expo.inOut); a single series is drawn in clay, heatmaps / the world map use the palette's
  sequential (or diverging) scale; the theme has dashed grid lines and an inverted tooltip.
  `prefers-reduced-motion` turns all of it off (`useReducedMotion` in
  `motion/useReducedMotion.ts`, the CSS rule in `styles/components.css`).
- **More motion** (round 3): magnetic buttons (`enableMagnetic`: `.magnetic` and dialogs'
  primary buttons lean x 20% / y 28% toward the pointer, 0.5s power3.out quickTo, springs back;
  New project, Add a chart, Save, Run, Create dataset carry the class); overlays enter with GSAP
  (`motion/overlays.ts`: modal from 86% at its trigger, back.out(1.5) 0.5s; menus 92%, back.out(2)
  0.4s; palette `.anim-palette`; toasts 30px, back.out(1.8)); exits are CSS keyframes (power2.in);
  `pop` (chips that appear, `.pop-in`), `bump` (a big number that changes on refresh), `shake`
  (refused login); the sidebar pill's stretch is a clip-path and the Tabs thumb uses it too; folding the sidebar clips it to the rail
  (0.32s) and slides the page (0.6s); tab content slides in 26px; wizard steps fill (0.9s
  expo.out, 0.12s apart) and the new dot pops.
- **Dashboard components** (`styles/vita.css`): the top bar (`shell/TopBar.tsx`: crumbs, the one
  search capsule, the date); the dashboard head (greeting, split title, summary line; settings in
  a quiet `.dash-toolbar`); chart cards (title + description subtitle, arrow to the editor, cache
  info as a clock tooltip, legend chips that toggle series, `TileFigures`: headline total /
  average, target figures, best period, and a range switch that reloads only that tile via
  `loadTileData(..., range)`); big numbers are KPI cards by default (`display.kpi_style` card /
  hero / classic, `kpi_target`; `charts/kpi.ts`; value top left unless a position is picked,
  delta chip, sparkline bottom right; the hero is the ember gradient with a progress bar);
  bars are lollipops by default for one upright unstacked series (`display.bar_style`,
  `bar_target`: dashed target line with its value, ember beads at or over it), horizontal bars
  are 10px rails; gauges are the 44-tick dial with side stats. These are `look`s
  applied in `EChart` (`chartLook.ts`), so builders and their tests are unchanged.
- **Focus**: every interactive element shows the `--focus-ring` (`:focus-visible`); Escape
  closes dialogs, menus and the palette (Radix does this; keep it).
- **CSS layers**: `styles/index.css` = vendor < theme < base (fonts, `base.css`, `App.css`) <
  components < utilities. Third-party CSS (react-grid-layout, react-resizable) is imported
  there into `vendor`, never from a component: unlayered CSS beats every layer, so App.css
  couldn't override it. No Tailwind preflight (base.css has the resets). Page-level styles
  live in `App.css` (organized by page); new components prefer Tailwind utilities.
- **Lazy chunks**: SQL Lab, chart editor, dashboard page, dataset editor, the schema diagram
  and the command palette are lazy-loaded; keep heavy libraries (Monaco, ECharts, TanStack,
  cmdk, dagre, chart code, the world map) out of the main bundle. GSAP core is in the main
  bundle on purpose (the shell's intro, pill and presses use it at first paint).

## Testing notes
- Backend tests run against a separate `vita_test` database (created and migrated
  automatically by `tests/conftest.py`), `vita_uploads_test`, and `sampledb_test` (a real
  user database built from `sampledb/init` each run; the backend container mounts it at
  `/sampledb-init`). **Every test database name ends in `_test`**: `tests/db_guard.py`
  (imported first by conftest) rewrites the settings before the app loads and refuses any
  connection to a real database of our servers, failing the run (`test_db_guard.py`).
- From inside Docker, the demo DB is host `sampledb` port 5432; a database on the Windows
  host is `host.docker.internal`.

## Commands
```sh
cp .env.example .env                       # first time only
docker compose up --build                  # start everything
docker compose exec backend pytest         # backend tests
docker compose exec backend ruff check . && docker compose exec backend mypy .   # lint + types
docker compose exec backend alembic revision --autogenerate -m "msg"   # new migration
docker compose exec backend alembic upgrade head                       # apply migrations
docker compose exec frontend npm run typecheck   # frontend type check (strict)
docker compose exec frontend npm test            # frontend tests (Vitest)
docker compose exec frontend npm run lint        # ESLint
docker compose exec frontend npm run check:contrast   # token contrast (WCAG)
docker compose -f docker-compose.prod.yml up -d --build   # production stack
docker compose logs -f scheduler                  # reports and alerts (Mailpit inbox: 127.0.0.1:8025)
```
After adding frontend dependencies: `docker compose up -d --build -V frontend`.
No local Python is required; run Python tooling inside the `backend` container.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

Rules:
- When graphify-out/graph.json exists, run `graphify query "<question>"` before your first grep, search or source-file read for a codebase question, and put this rule in every subagent prompt that explores code. Read raw files only for lines the graph or an earlier read already located. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. When the answer is under a Markdown heading, `graphify section "<heading>"` prints that section's text, so the .md need not be opened. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
- A committed graphify-out/graph.json is rewritten whole on every build, so a large diff to it in a pull request is expected. Do not flag it as churn or suggest skipping the graph rebuild or its hooks.
