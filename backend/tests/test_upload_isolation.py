# ruff: noqa: F811  (pytest fixtures imported from test_uploads)
"""Part 18 round 2: each project's uploads live in its own schema, read by its own database
role. The database itself keeps project A from reading project B's files, whatever the SQL.
"""

from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.models import Connection, Dataset, SavedQuery
from app.uploads import bootstrap
from tests.test_permissions import login_as, new_user
from tests.test_uploads import (  # noqa: F401  (fixtures)
    TEST_UPLOADS_DB,
    do_import,
    reader,
    uploads_connection_id,
    uploads_db,
    uploads_server,
)


def upload_to(client: TestClient, project: int, content: str, name: str) -> dict[str, Any]:
    response = client.post(
        f"/api/uploads?project_id={project}",
        content=content.encode(),
        headers={"X-File-Name": name},
    )
    assert response.status_code == 201, response.text
    job = do_import(client, response.json())
    assert job["status"] == "done", job
    return job


@pytest.fixture
def two_projects(client: TestClient, uploads_db: bootstrap.UploadsServer) -> tuple[int, int]:
    a = client.post("/api/projects", json={"name": "A"}).json()["id"]
    b = client.post("/api/projects", json={"name": "B"}).json()["id"]
    upload_to(client, a, "x\n1\n", "alpha.csv")
    upload_to(client, b, "secret\n42\n", "bravo.csv")
    return a, b


def query(client: TestClient, project: int, text: str) -> Any:
    body = {"connection_id": uploads_connection_id(client), "project_id": project, "sql": text}
    return client.post("/api/query", json=body)


RAW_SQL_INTO_B = [
    "SELECT * FROM project_{b}.bravo",
    'SELECT * FROM "project_{b}"."bravo"',
    "WITH t AS (SELECT * FROM project_{b}.bravo) SELECT * FROM t",
    "SELECT query_to_xml('SELECT * FROM project_{b}.bravo', true, false, '')",
    "SELECT * FROM project_{a}.alpha JOIN project_{b}.bravo ON true",
    "SELECT table_to_xml('project_{b}.bravo'::regclass, true, false, '')",
]


@pytest.mark.parametrize("statement", RAW_SQL_INTO_B)
def test_project_a_cant_read_project_bs_uploads_with_raw_sql(
    client: TestClient, two_projects: tuple[int, int], statement: str
) -> None:
    a, b = two_projects
    assert query(client, a, "SELECT * FROM alpha").json()["rows"] == [[1]]  # its own: fine
    refused = query(client, a, statement.format(a=a, b=b))
    assert refused.status_code == 400, refused.text
    assert refused.json()["detail"]["kind"] == "permission"


def test_even_the_database_role_itself_cant(
    client: TestClient, uploads_db: bootstrap.UploadsServer, two_projects: tuple[int, int]
) -> None:
    """Outside Vita entirely: project A's own credentials, straight to Postgres."""
    a, b = two_projects
    with reader(uploads_db, a) as conn:
        assert conn.execute("SELECT x FROM alpha").fetchall() == [(1,)]  # search_path = its own
    for statement in [
        f"SELECT * FROM project_{b}.bravo",
        f"SELECT query_to_xml('SELECT * FROM project_{b}.bravo', true, false, '')",
        f"SET ROLE {bootstrap.project_role(b, uploads_db)}",
    ]:
        with reader(uploads_db, a) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
            conn.execute(statement)
    # The shared reader (the connection's stored user) reads nothing at all.
    shared = psycopg.connect(
        host=uploads_db.host, port=uploads_db.port, dbname=uploads_db.database,
        user=uploads_db.reader, password=uploads_db.password(uploads_db.reader),
    )  # fmt: skip
    with shared as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute(f"SELECT * FROM project_{a}.alpha")


def test_datasets_and_editors_stay_in_their_project(
    client: TestClient, two_projects: tuple[int, int]
) -> None:
    a, b = two_projects
    conn_id = uploads_connection_id(client)
    sneaky = client.post(
        "/api/datasets",
        json={"name": "Sneaky", "connection_id": conn_id, "kind": "sql", "project_id": a,
              "sql": f"SELECT * FROM project_{b}.bravo"},
    )  # fmt: skip
    assert sneaky.status_code == 400 and sneaky.json()["detail"]["kind"] == "permission"
    table = client.post(
        "/api/datasets",
        json={"name": "Sneaky", "connection_id": conn_id, "kind": "table", "project_id": a,
              "schema": f"project_{b}", "table_name": "bravo"},
    )  # fmt: skip
    assert table.status_code == 400

    editor_id = new_user(client, "ed@example.com")
    client.put(f"/api/projects/{a}/members/{editor_id}", json={"role": "editor"})
    editor = login_as("ed@example.com")
    # Naming project B (a member of A only): not found. A's own files: fine.
    assert query(editor, b, "SELECT 1").status_code == 404
    assert query(editor, a, "SELECT * FROM alpha").status_code == 200
    assert query(editor, a, f"SELECT * FROM project_{b}.bravo").status_code == 400
    # Browsing shows only the project's own schema and tables.
    base = f"/api/connections/{conn_id}/schemas"
    assert editor.get(f"{base}?project_id={a}").json() == [f"project_{a}"]
    tables = editor.get(f"{base}/project_{a}/tables?project_id={a}").json()
    assert [t["name"] for t in tables] == ["alpha"]
    assert editor.get(f"{base}/project_{b}/tables?project_id={b}").status_code == 404
    editor.close()


def test_deleting_a_project_drops_its_schema_and_role(
    client: TestClient, uploads_db: bootstrap.UploadsServer, two_projects: tuple[int, int]
) -> None:
    a, b = two_projects
    assert client.delete(f"/api/projects/{b}?confirm=B").status_code == 204
    with psycopg.connect(bootstrap._admin_conninfo(TEST_UPLOADS_DB)) as admin:
        schemas = {r[0] for r in admin.execute("SELECT nspname FROM pg_namespace")}
        roles = {r[0] for r in admin.execute("SELECT rolname FROM pg_roles")}
    assert f"project_{b}" not in schemas and f"project_{a}" in schemas
    assert bootstrap.project_role(b, uploads_db) not in roles


# ---------- moving the tables of before Part 18 ----------


def test_startup_moves_shared_tables_into_their_projects(
    client: TestClient,
    uploads_db: bootstrap.UploadsServer,
    session_factory: sessionmaker[Session],
) -> None:
    """Before Part 18 every table was in `uploads`, read by one shared role. Startup moves
    each into its project's schema (a copy for a second project using it); datasets, SQL
    datasets, saved queries and charts keep working."""
    a = client.post("/api/projects", json={"name": "A"}).json()["id"]
    b = client.post("/api/projects", json={"name": "B"}).json()["id"]
    with psycopg.connect(bootstrap._admin_conninfo(TEST_UPLOADS_DB), autocommit=True) as admin:
        for table, rows in (("old_sales", "(1), (2), (3)"), ("lonely", "(9)")):
            admin.execute(sql.SQL("CREATE TABLE {} (n integer)").format(sql.Identifier("uploads", table)))  # fmt: skip
            admin.execute(sql.SQL(f"INSERT INTO {{}} VALUES {rows}").format(sql.Identifier("uploads", table)))  # fmt: skip
            admin.execute(sql.SQL("ALTER TABLE {} OWNER TO {}").format(sql.Identifier("uploads", table), sql.Identifier(uploads_db.writer)))  # fmt: skip
    with session_factory() as db:
        conn = db.scalars(select(Connection).where(Connection.builtin == "uploads")).one()
        db.add_all([
            Dataset(project_id=a, name="Old sales", connection_id=conn.id, kind="table",
                    schema="uploads", table_name="old_sales"),
            Dataset(project_id=b, name="Sales total", connection_id=conn.id, kind="sql",
                    sql="SELECT SUM(n) AS total FROM uploads.old_sales"),
            SavedQuery(project_id=a, name="Q", connection_id=conn.id,
                       sql='SELECT * FROM "uploads".old_sales'),
        ])  # fmt: skip
        db.commit()
        bootstrap.migrate_shared_tables(db, uploads_db, conn)
        bootstrap.migrate_shared_tables(db, uploads_db, conn)  # twice: nothing more happens
        datasets = {d.name: d for d in db.scalars(select(Dataset))}
        assert datasets["Old sales"].schema == f"project_{a}"
        assert datasets["Sales total"].sql == f"SELECT SUM(n) AS total FROM project_{b}.old_sales"
        assert db.scalars(select(SavedQuery)).one().sql == f"SELECT * FROM project_{a}.old_sales"
        ids = {name: d.id for name, d in datasets.items()}

    # Each project reads its own copy, as its own role; nobody used `lonely`: left alone.
    with reader(uploads_db, a) as c:
        assert c.execute("SELECT count(*) FROM old_sales").fetchone() == (3,)
    with reader(uploads_db, b) as c:
        assert c.execute("SELECT count(*) FROM old_sales").fetchone() == (3,)
    with psycopg.connect(bootstrap._admin_conninfo(TEST_UPLOADS_DB)) as admin:
        where = admin.execute(
            "SELECT schemaname, tableowner FROM pg_tables WHERE tablename = 'old_sales' ORDER BY 1"
        ).fetchall()
        assert where == [(f"project_{a}", uploads_db.writer), (f"project_{b}", uploads_db.writer)]
        assert admin.execute("SELECT schemaname FROM pg_tables WHERE tablename = 'lonely'").fetchall() == [("uploads",)]  # fmt: skip
        admin.execute("DROP TABLE uploads.lonely")
        admin.commit()

    # Charts on the moved data work through the API (Sync reads columns as the project).
    for dataset_id in ids.values():
        assert client.post(f"/api/datasets/{dataset_id}/sync").status_code == 200
    count = client.post(
        "/api/chart-data",
        json={"viz_type": "big_number", "query": {"dataset_id": ids["Old sales"], "metrics": [{"aggregate": "COUNT", "column": "n"}]}},
    )  # fmt: skip
    assert count.status_code == 200, count.text
    assert count.json()["rows"] == [[3]]
    total = client.post(
        "/api/chart-data",
        json={"viz_type": "big_number", "query": {"dataset_id": ids["Sales total"],
              "metrics": [{"aggregate": "SUM", "column": "total"}]}},
    )  # fmt: skip
    assert total.status_code == 200, total.text


def test_tests_never_touch_the_real_uploads_database() -> None:
    """Any test deleting a project drops that project's uploads schema: every test must run
    against the test Uploads database (conftest), never the one with real files."""
    assert bootstrap.server().database == TEST_UPLOADS_DB
