#!/usr/bin/env bash
# Restore Vita's metadata database from a backup made with scripts/backup.sh, and the
# uploaded files from the <name>.uploads.dump (+ <name>.uploads.roles.sql) next to it.
# This REPLACES all current Vita data. A safety backup of the current data is taken first.
#
#   scripts/restore.sh backups/vita-20261105-101500.dump
#   scripts/restore.sh -f docker-compose.prod.yml backups/vita-20261105-101500.dump
#   scripts/restore.sh --yes ...        # don't ask for confirmation
#
# Other databases of the same server (scripts/backup-roundtrip.sh uses this):
#   VITA_BACKUP_METADATA_DB=<name>   instead of POSTGRES_DB
#   VITA_UPLOADS_DB=<name>           instead of the one in .env
# Missing databases are created.
#
# The .env must have the same VITA_SECRET_KEY as when the backup was made, or saved
# connection passwords can't be decrypted (they would have to be re-entered).
set -euo pipefail
cd "$(dirname "$0")/.."

compose=(docker compose)
compose_file_args=()
assume_yes=false
while [[ $# -gt 0 ]]; do
  case "$1" in
    -f) compose+=(-f "$2"); compose_file_args=(-f "$2"); shift 2 ;;
    -y | --yes) assume_yes=true; shift ;;
    -*) echo "Unknown option: $1" >&2; exit 2 ;;
    *) break ;;
  esac
done
file="${1:-}"
if [[ -z "$file" || ! -f "$file" ]]; then
  echo "Usage: scripts/restore.sh [-f compose-file] [--yes] <backup.dump>" >&2
  exit 2
fi

uploads_file="${file%.dump}.uploads.dump"
roles_file="${file%.dump}.uploads.roles.sql"
metadata_db="${VITA_BACKUP_METADATA_DB:-}"
# The Uploads database: VITA_UPLOADS_DB (environment, else .env), else vita_uploads.
uploads_db="${VITA_UPLOADS_DB:-$(sed -n 's/^VITA_UPLOADS_DB=//p' .env 2>/dev/null | tail -n 1 | tr -d '\r" ')}"
uploads_db="${uploads_db:-vita_uploads}"

if [[ "$assume_yes" != true ]]; then
  read -r -p "This replaces ALL current Vita data with $file. Type 'restore' to continue: " answer
  [[ "$answer" == "restore" ]] || { echo "Cancelled."; exit 1; }
fi

db=("${compose[@]}" exec -T -e META_DB="$metadata_db" -e UPLOADS_DB="$uploads_db" db)

"${compose[@]}" up -d --wait db

if "${db[@]}" sh -c 'psql -U "$POSTGRES_USER" -d "${META_DB:-$POSTGRES_DB}" -qc "" >/dev/null 2>&1'; then
  echo "Taking a safety backup of the current data first..."
  scripts/backup.sh "${compose_file_args[@]}" backups/pre-restore
else
  echo "The metadata database doesn't exist yet: nothing to keep a safety copy of."
fi

echo "Stopping the backend..."
"${compose[@]}" stop backend

echo "Restoring $file..."
# Start from an empty schema so tables added after the backup don't get in the way.
"${db[@]}" sh -c '
  set -e
  name="${META_DB:-$POSTGRES_DB}"
  psql -U "$POSTGRES_USER" -d "$name" -qc "" >/dev/null 2>&1 || createdb -U "$POSTGRES_USER" "$name"
  psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$name" -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"'
"${db[@]}" sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "${META_DB:-$POSTGRES_DB}" --no-owner --exit-on-error --single-transaction' \
  <"$file"

restored_uploads=false
if [[ -f "$uploads_file" ]]; then
  echo "Restoring uploaded files from $uploads_file..."
  # The database is created if it's missing; every project schema (and the old shared one)
  # goes first, so tables uploaded after the backup don't stay behind.
  "${db[@]}" sh -c '
    set -e
    psql -U "$POSTGRES_USER" -d "$UPLOADS_DB" -qc "" >/dev/null 2>&1 || createdb -U "$POSTGRES_USER" "$UPLOADS_DB"
    for schema in $(psql -U "$POSTGRES_USER" -d "$UPLOADS_DB" -Atc \
        "SELECT nspname FROM pg_namespace WHERE nspname = '"'"'uploads'"'"' OR nspname LIKE '"'"'project\\_%'"'"'"); do
      psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$UPLOADS_DB" -c "DROP SCHEMA \"$schema\" CASCADE"
    done'
  # The roles first (the dump's grants name them). Older backups have no roles file: the
  # repair step below creates them anyway.
  if [[ -f "$roles_file" ]]; then
    "${db[@]}" sh -c 'psql -v ON_ERROR_STOP=1 -q -U "$POSTGRES_USER" -d "$UPLOADS_DB"' <"$roles_file"
  fi
  # Tables come back owned by the admin user, with their grants. Older backups were made
  # without grants (--no-acl): the repair step grants again either way.
  "${db[@]}" sh -c \
    'pg_restore -U "$POSTGRES_USER" -d "$UPLOADS_DB" --no-owner --exit-on-error --single-transaction' \
    <"$uploads_file"
  restored_uploads=true
else
  echo "No $uploads_file: uploaded files are left as they are."
fi

echo "Starting the backend (it runs any newer migrations)..."
"${compose[@]}" start backend

if [[ "$restored_uploads" == true ]]; then
  echo "Setting up the uploads' roles, passwords and grants again..."
  # Passwords (from VITA_SECRET_KEY), CONNECT, each project role's grants, table owners.
  "${compose[@]}" exec -T -e VITA_UPLOADS_DB="$uploads_db" backend python -m app.uploads.repair
fi

echo "Restored $file. You may have to log in again."
