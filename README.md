<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/brand/vita-wordmark-dark.svg">
    <source media="(prefers-color-scheme: light)" srcset="docs/brand/vita-wordmark-light.svg">
    <img alt="Vita" src="docs/brand/vita-wordmark-light.svg" width="200">
  </picture>
</p>

<p align="center">
  Self-hosted dashboards and reports for teams that keep their data in Postgres, MySQL or spreadsheets.
</p>

![A Vita dashboard: sales figures, a profit chart by sub-category, a gauge and sales over time](docs/images/dashboard.png)

## Contents

- [What it does](#what-it-does)
- [Quick start](#quick-start)
- [Configuration](#configuration)
- [Production](#production)
- [Development](#development)
- [Built with](#built-with)
- [Status](#status)
- [License](#license)

## What it does

### Connect your databases

Add PostgreSQL and MySQL databases per project. Passwords are stored encrypted, and every
query runs read-only, with a row limit and a timeout. Use a read-only database user anyway:
the database's own permissions are the real protection.

### SQL Lab

Write SQL with autocomplete, browse schemas as a list or a diagram, and keep saved queries
and history. Results can be exported to CSV or saved as a dataset.

![SQL Lab with a query on Superstore and its results](docs/images/sql-lab.png)

### Charts and dashboards

Pick a dataset and one of 15 chart types: table, big number, bar, line, area, combo, pie,
treemap, funnel, gauge, pivot table, heatmap, scatter, histogram and world map. Vita writes
the SQL. Place charts and text on a dashboard grid, and set auto-refresh and caching.

![The chart editor: data settings on the left, a combo chart of sales and profit margin on the right](docs/images/chart-editor.png)

### Filters and cross-filters

Dashboards take time range, value and number range filters, with defaults and values kept
in the URL. Click a bar, a slice or a table row to filter the other charts by it.

### File uploads

Upload a CSV, TSV or Excel (.xlsx) file and it becomes a table and a dataset. Vita guesses the
column types, shows the problems it finds, and asks before guessing an ambiguous date
order. You can replace or append the file later.

### Projects and roles

Projects work like folders: each has its own connections, uploads, datasets, charts and
dashboards. Members are viewers, editors or owners, and the backend enforces every rule.
Admins manage users and see every project.

![The projects page](docs/images/projects.png)

### Share links

Share a dashboard by link with project members, or with anyone when an admin allows public
links. Links can expire and be turned off.

### Scheduled reports and alerts

Email a dashboard or a chart daily, weekly or monthly as images, a PDF or CSV files. Alerts
watch a number and email when it goes above or below a value or changes by a percentage.

<img src="docs/images/report-email.png" alt="A report email as it arrives: total sales, profit margin, orders and a chart" width="800">

### Client color palettes

Give a project or a single dashboard its own brand colors, with fixed colors for given
values. Vita checks a palette for contrast and colorblind readers, and suggests a better
order. Palettes can be exported and imported as JSON.

![The Sales dashboard in the dark theme](docs/images/dashboard-dark.png)

## Quick start

You need Docker with Docker Compose v2. On Windows, use Git Bash for the commands below.

```sh
git clone https://github.com/piiirlo/vita.git
cd vita
cp .env.example .env
```

Generate a secret key and paste it into `.env` as `VITA_SECRET_KEY`:

```sh
docker compose run --rm --no-deps backend python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

In `.env`, also change `POSTGRES_PASSWORD` (and the same password in `DATABASE_URL`) and
`VITA_ADMIN_PASSWORD` (at least 8 characters). Then start Vita:

```sh
docker compose up --build
```

Open http://localhost:5173 and log in with `VITA_ADMIN_USERNAME` and
`VITA_ADMIN_PASSWORD`. The project setup takes you from a connection to a first chart.

The stack includes a demo PostgreSQL database. Connect to it with host `sampledb`, port
`5432`, and the `SAMPLEDB_*` values from `.env`. Report emails go to Mailpit, a local
inbox at http://localhost:8025.

## Configuration

All settings live in `.env`. `.env.example` lists them all with comments.

| Setting | What it does |
|---|---|
| `VITA_SECRET_KEY` | Encrypts saved connection passwords; Vita also derives its internal keys from it. Required. |
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `DATABASE_URL` | Vita's own database. Keep `DATABASE_URL` in step with the others. |
| `VITA_ADMIN_USERNAME`, `VITA_ADMIN_PASSWORD` | The first admin, created on the first start. Changing them later doesn't change an existing user. |
| `VITA_PUBLIC_URL` | The address people open Vita at. Links in emails use it. |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_TLS` | The mail server for reports and alerts. `SMTP_TLS` is `none`, `starttls` or `ssl`. |
| `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` | The mail account and the sender address. |
| `VITA_COOKIE_SECURE` | `auto` sends the login cookie over HTTPS only, except on `localhost`. |
| `VITA_UPLOAD_MAX_MB` | The largest file you can upload. |

To reset a forgotten admin password:

```sh
docker compose exec backend python -m app.reset_password
```

## Production

`docker-compose.prod.yml` serves the built frontend with nginx, runs the backend without
reload and runs migrations on start. It uses its own project name (`vita-prod`), so its data
is separate from the development stack.

```sh
docker compose -f docker-compose.prod.yml up -d --build
```

Vita listens on http://127.0.0.1:8080 (`VITA_HTTP_PORT`, `VITA_BIND_ADDRESS`). Put it
behind an HTTPS reverse proxy before opening it to a network, and set `VITA_PUBLIC_URL` to
the address people use.

Back up and restore with the scripts. A backup covers Vita's database and the uploaded
tables. A restore replaces all current data, after saving a safety backup.

```sh
scripts/backup.sh -f docker-compose.prod.yml
scripts/restore.sh -f docker-compose.prod.yml backups/vita-20261105-221852.dump
```

> [!WARNING]
> Keep `VITA_SECRET_KEY` safe, and back it up apart from the backups. Without the same key,
> saved connection passwords can't be decrypted and must be entered again. Don't change it
> on a running install.

## Development

```sh
docker compose exec backend pytest
docker compose exec backend ruff check .
docker compose exec backend mypy .
docker compose exec frontend npm test
docker compose exec frontend npm run lint
docker compose exec frontend npm run typecheck
```

## Built with

FastAPI, SQLAlchemy, PostgreSQL, React, TypeScript, Apache ECharts and Monaco. The fonts
are Urbanist, Inter and JetBrains Mono, under the SIL Open Font License.

## Status

Vita is in active development and hasn't reached 1.0. Expect changes between versions.

## License

License: to be decided.
