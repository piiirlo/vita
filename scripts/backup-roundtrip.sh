#!/usr/bin/env bash
# Proves scripts/backup.sh + scripts/restore.sh keep uploaded files, on throwaway databases
# of the DEV stack (never the prod stack): a metadata database `vita_roundtrip` and an Uploads
# database `vita_roundtrip_uploads` (its roles are named after it, so the dev roles are left
# alone).
#
#   scripts/backup-roundtrip.sh
#
# 1. a fresh Vita in those databases: two projects, a CSV uploaded into each
# 2. backup.sh
# 3. drop everything: both databases and every role of the throwaway Uploads database
# 4. restore.sh --yes (it restarts the dev backend once)
# 5. check: the row counts through the API (chart data), each project's role reads its own
#    schema and not the other's, the shared reader reads nothing, the writer owns the tables
# 6. drop the throwaway databases and roles again
set -euo pipefail
cd "$(dirname "$0")/.."

compose=(docker compose)  # the dev stack only: no -f
meta=vita_roundtrip
uploads=vita_roundtrip_uploads
out_dir="$(mktemp -d)"

py() {
  "${compose[@]}" exec -T -e RT_META="$meta" -e RT_UPLOADS="$uploads" backend python - "$1" <<'PY'
import os
import sys

from sqlalchemy.engine import make_url

# Everything below talks to the throwaway databases only.
url = make_url(os.environ["DATABASE_URL"]).set(database=os.environ["RT_META"])
os.environ["DATABASE_URL"] = url.render_as_string(hide_password=False)
os.environ["VITA_UPLOADS_DB"] = os.environ["RT_UPLOADS"]
os.environ["VITA_UPLOADS_ON_STARTUP"] = "true"

import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FILES = {"Alpha": ("alpha.csv", "city,amount\nOslo,1\nBergen,2\nTromso,3\n"),
         "Bravo": ("bravo.csv", "code,score\na,1\nb,2\nc,3\nd,4\ne,5\n")}  # fmt: skip


def logged_in(client: TestClient) -> TestClient:
    body = {"username": os.environ["VITA_ADMIN_USERNAME"], "password": os.environ["VITA_ADMIN_PASSWORD"]}
    assert client.post("/api/auth/login", json=body).status_code == 200
    return client


def seed() -> None:
    from alembic import command
    from alembic.config import Config

    command.upgrade(Config("alembic.ini"), "head")
    from app.main import app

    with TestClient(app, base_url="http://localhost") as client:  # startup: admin + Uploads
        logged_in(client)
        for name, (file_name, text) in FILES.items():
            project = client.post("/api/projects", json={"name": name}).json()["id"]
            preview = client.post(f"/api/uploads?project_id={project}", content=text.encode(),
                                  headers={"X-File-Name": file_name})  # fmt: skip
            assert preview.status_code == 201, preview.text
            p = preview.json()
            client.post(f"/api/uploads/{p['upload_id']}/import",
                        json={"options": p["options"], "dataset_name": p["dataset_name"]})  # fmt: skip
            job = client.get(f"/api/uploads/{p['upload_id']}").json()
            assert job["status"] == "done", job
            print(f"  {name} (project {project}): {job['row_count']} rows in table {job['table_name']}")


def verify() -> None:
    from app.main import app
    from app.uploads import bootstrap

    problems: list[str] = []
    with TestClient(app, base_url="http://localhost") as client:
        logged_in(client)
        projects = {p["name"]: p["id"] for p in client.get("/api/projects").json()}
        datasets = [d for d in client.get("/api/datasets").json() if d["is_upload"]]
        for d in datasets:
            data = client.post("/api/chart-data", json={"viz_type": "big_number",
                "query": {"dataset_id": d["id"], "metrics": ["count"]}})  # fmt: skip
            rows = data.json()["rows"][0][0] if data.status_code == 200 else data.text
            print(f"  chart data, dataset {d['name']} ({d['schema']}.{d['table_name']}): {rows} rows")
            expected = 3 if d["project_id"] == projects["Alpha"] else 5
            if rows != expected:
                problems.append(f"{d['name']}: {rows} rows, expected {expected}")

    s = bootstrap.server()
    tables = {projects["Alpha"]: "alpha", projects["Bravo"]: "bravo"}

    def connect(role: str) -> psycopg.Connection:
        return psycopg.connect(host=s.host, port=s.port, dbname=s.database, user=role,
                               password=bootstrap.derived_password(role))  # fmt: skip

    for project, table in tables.items():
        role = bootstrap.project_role(project, s)
        with connect(role) as conn:
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
            print(f"  {role} reads its own {table}: {count[0]} rows")
        for other, other_table in tables.items():
            if other == project:
                continue
            try:
                with connect(role) as conn:
                    conn.execute(f"SELECT count(*) FROM {bootstrap.project_schema(other)}.{other_table}")
                problems.append(f"{role} could read project {other}'s {other_table}")
            except psycopg.errors.InsufficientPrivilege:
                print(f"  {role} can't read project {other}'s {other_table}: permission denied (good)")
    for project, table in tables.items():
        try:
            with connect(s.reader) as conn:
                conn.execute(f"SELECT count(*) FROM {bootstrap.project_schema(project)}.{table}")
            problems.append(f"the shared reader could read {table}")
        except psycopg.errors.InsufficientPrivilege:
            pass
    print("  the shared reader reads nothing (good)")
    with psycopg.connect(bootstrap._admin_conninfo(s.database)) as admin:
        owners = admin.execute("SELECT DISTINCT tableowner FROM pg_tables WHERE schemaname LIKE 'project\\_%'").fetchall()
    if owners != [(s.writer,)]:
        problems.append(f"table owners {owners}, expected {s.writer}")
    print(f"  tables owned by {owners}")
    if problems:
        print("FAILED:\n  " + "\n  ".join(problems))
        sys.exit(1)


{"seed": seed, "verify": verify}[sys.argv[1]]()
PY
}

drop_all() {
  "${compose[@]}" exec -T -e META="$meta" -e UPLOADS="$uploads" db sh -c '
    set -e
    psql -q -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$META\" WITH (FORCE)"
    psql -q -U "$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS \"$UPLOADS\" WITH (FORCE)"
    for role in $(psql -U "$POSTGRES_USER" -d postgres -Atc "SELECT rolname FROM pg_roles WHERE rolname LIKE '"'"'${UPLOADS}\\_%'"'"'"); do
      psql -q -U "$POSTGRES_USER" -d postgres -c "DROP ROLE \"$role\""
    done'
}

export VITA_BACKUP_METADATA_DB="$meta" VITA_UPLOADS_DB="$uploads"

echo "== 1. A fresh Vita in $meta / $uploads: two projects, a CSV each"
drop_all
"${compose[@]}" exec -T db sh -c "createdb -U \"\$POSTGRES_USER\" $meta"
py seed

echo "== 2. Back up"
scripts/backup.sh "$out_dir"
dump="$(ls "$out_dir"/vita-*.dump | grep -v uploads | head -n 1)"
echo "  roles file:"
sed 's/^/    /' "${dump%.dump}.uploads.roles.sql"

echo "== 3. Drop everything (both databases, every $uploads role)"
drop_all

echo "== 4. Restore"
scripts/restore.sh --yes "$dump"

echo "== 5. Check"
py verify

echo "== 6. Clean up"
drop_all
rm -rf "$out_dir"
echo "Round trip OK."
