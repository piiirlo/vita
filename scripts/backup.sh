#!/usr/bin/env bash
# Back up Vita's metadata database (connections, queries, datasets, charts, dashboards,
# users) to a dated file with pg_dump (custom format), and the uploaded files (the Uploads
# database) next to it:
#   <name>.uploads.dump       every project's schema (project_<id>) and the old `uploads`
#                             schema, with their grants (no owners)
#   <name>.uploads.roles.sql  the upload roles those grants name (<db>_reader, <db>_writer,
#                             <db>_p<id>); no passwords: they are derived from VITA_SECRET_KEY
#
#   scripts/backup.sh                                   # dev stack  -> backups/
#   scripts/backup.sh -f docker-compose.prod.yml        # prod stack -> backups/
#   scripts/backup.sh -f docker-compose.prod.yml /mnt/backups
#
# Other databases of the same server (scripts/backup-roundtrip.sh uses this):
#   VITA_BACKUP_METADATA_DB=<name>   instead of POSTGRES_DB
#   VITA_UPLOADS_DB=<name>           instead of the one in .env
#
# IMPORTANT: also keep VITA_SECRET_KEY (from .env) somewhere safe. Saved connection
# passwords in the backup are encrypted with it; without the same key they can't be
# decrypted after a restore.
set -euo pipefail
cd "$(dirname "$0")/.."

compose=(docker compose)
if [[ "${1:-}" == "-f" ]]; then
  compose+=(-f "$2")
  shift 2
fi
out_dir="${1:-backups}"
mkdir -p "$out_dir"
file="$out_dir/vita-$(date +%Y%m%d-%H%M%S).dump"
metadata_db="${VITA_BACKUP_METADATA_DB:-}"
# The Uploads database: VITA_UPLOADS_DB (environment, else .env), else vita_uploads.
uploads_db="${VITA_UPLOADS_DB:-$(sed -n 's/^VITA_UPLOADS_DB=//p' .env 2>/dev/null | tail -n 1 | tr -d '\r" ')}"
uploads_db="${uploads_db:-vita_uploads}"

"${compose[@]}" exec -T -e META_DB="$metadata_db" db sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "${META_DB:-$POSTGRES_DB}" --format=custom' \
  >"$file.partial"
mv "$file.partial" "$file"

uploads_file="${file%.dump}.uploads.dump"
roles_file="${file%.dump}.uploads.roles.sql"
if "${compose[@]}" exec -T -e UPLOADS_DB="$uploads_db" db sh -c \
  'psql -U "$POSTGRES_USER" -d "$UPLOADS_DB" -qc "" >/dev/null 2>&1'; then
  # Every project's schema and the old shared one, with their grants. No owners: restore.sh
  # gives the tables back to the writer.
  "${compose[@]}" exec -T -e UPLOADS_DB="$uploads_db" db sh -c \
    'pg_dump -U "$POSTGRES_USER" -d "$UPLOADS_DB" --schema=uploads --schema="project_*" --no-owner --format=custom' \
    >"$uploads_file.partial"
  mv "$uploads_file.partial" "$uploads_file"

  # The roles (cluster-wide, named after the database). CREATE ROLE becomes "create unless
  # it exists", so the file also restores over roles that are still there.
  "${compose[@]}" exec -T db sh -c 'pg_dumpall -U "$POSTGRES_USER" --roles-only --no-role-passwords' |
    tr -d '\r' |
    { grep -E "^(CREATE|ALTER) ROLE ${uploads_db}_(reader|writer|p[0-9]+)[ ;]" || true; } |
    sed -E 's/^CREATE ROLE ([a-z0-9_]+);$/DO $$ BEGIN CREATE ROLE \1; EXCEPTION WHEN duplicate_object THEN NULL; END $$;/' \
    >"$roles_file.partial"
  mv "$roles_file.partial" "$roles_file"

  counts="$("${compose[@]}" exec -T -e UPLOADS_DB="$uploads_db" db sh -c \
    "psql -U \"\$POSTGRES_USER\" -d \"\$UPLOADS_DB\" -Atc \"SELECT count(DISTINCT schemaname) || ' schema(s), ' || count(*) || ' table(s)' FROM pg_tables WHERE schemaname = 'uploads' OR schemaname LIKE 'project\\_%'\"" |
    tr -d '\r')"
  echo "Uploaded files ($counts) written to $uploads_file ($(du -h "$uploads_file" | cut -f1)),"
  echo "their roles ($(grep -c '^DO ' "$roles_file" || true)) to $roles_file."
else
  echo "No Uploads database ($uploads_db) yet: nothing uploaded to back up."
fi

echo "Backup written to $file ($(du -h "$file" | cut -f1))."
echo "Keep VITA_SECRET_KEY from .env safe as well: saved connection passwords need it."
