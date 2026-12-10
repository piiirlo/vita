"""Set up the Uploads database again after a restore (`scripts/restore.sh` runs it):

    python -m app.uploads.repair

The same as startup's step for it (`bootstrap.ensure_database`), on its own: roles and their
passwords (derived from VITA_SECRET_KEY), CONNECT, every project schema's own role and
grants, restored tables given back to the writer. Idempotent. VITA_UPLOADS_DB says which
database. Prints each project schema with its tables.
"""

import psycopg

from app.uploads import bootstrap


def main() -> None:
    s = bootstrap.ensure_database()
    with psycopg.connect(bootstrap._admin_conninfo(s.database)) as admin:
        rows = admin.execute(
            "SELECT schemaname, count(*) FROM pg_tables "
            "WHERE schemaname LIKE %s OR schemaname = %s GROUP BY 1 ORDER BY 1",
            (bootstrap.PROJECT_PREFIX.replace("_", r"\_") + "%", bootstrap.SCHEMA),
        ).fetchall()
    print(f"Uploads database {s.database} is set up:")
    for schema, tables in rows:
        print(f"  {schema}: {tables} table(s)")


if __name__ == "__main__":
    main()
