#!/usr/bin/env bash
# Restore a ClipForge backup made by scripts/backup.sh.
#
#   scripts/restore.sh DUMP_FILE [--media TAR_FILE] [--database NAME] [--host-dir DIR] [--yes]
#
# Restoring replaces the data in the target database. Stop the app first (make down, then start
# only postgres: docker compose -f infra/docker-compose.yml up -d postgres).
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: scripts/restore.sh DUMP_FILE [options]

  --media TAR_FILE    also unpack this media archive into <host-dir>/media (files with the
                      same name are overwritten; nothing is deleted)
  --database NAME     restore into this database instead of the configured one; it is created
                      when it does not exist (use it to try a backup without touching live data)
  --host-dir DIR      folder that holds media/ (default: $CLIPFORGE_HOST_DIR or ~/ClipForge)
  --yes               skip the confirmation prompt
  -h, --help          show this help
USAGE
}

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"

host_dir="${CLIPFORGE_HOST_DIR:-$HOME/ClipForge}"
dump=""
media_tar=""
database=""
assume_yes=0

while [ $# -gt 0 ]; do
  case "$1" in
    --media) media_tar="${2:?--media needs a file}"; shift 2 ;;
    --database) database="${2:?--database needs a name}"; shift 2 ;;
    --host-dir) host_dir="${2:?--host-dir needs a folder}"; shift 2 ;;
    --yes) assume_yes=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    *)
      if [ -n "$dump" ]; then echo "Only one dump file can be restored." >&2; exit 2; fi
      dump="$1"; shift ;;
  esac
done

if [ -z "$dump" ]; then usage >&2; exit 2; fi
if [ ! -f "$dump" ]; then echo "Dump file not found: $dump" >&2; exit 1; fi
if [ -n "$media_tar" ] && [ ! -f "$media_tar" ]; then
  echo "Media archive not found: $media_tar" >&2; exit 1
fi
if [ -n "$database" ] && ! [[ "$database" =~ ^[A-Za-z_][A-Za-z0-9_]{0,62}$ ]]; then
  echo "Database names may only use letters, digits and underscores." >&2; exit 2
fi

compose=(docker compose)
if [ -f "$repo_root/.env" ]; then
  compose+=(--env-file "$repo_root/.env")
fi
compose+=(-f "$repo_root/infra/docker-compose.yml")

if ! "${compose[@]}" ps --status running --services 2>/dev/null | grep -qx postgres; then
  echo "The postgres container is not running. Start it, then run the restore again." >&2
  exit 1
fi

target="$database"
if [ -z "$target" ]; then
  target="$("${compose[@]}" exec -T postgres sh -c 'printf %s "$POSTGRES_DB"')"
fi

echo "This will REPLACE the contents of database '$target' with $dump"
if [ -n "$media_tar" ]; then
  echo "and unpack $media_tar into $host_dir/media (existing files with the same name are overwritten)."
fi
if [ "$assume_yes" -ne 1 ]; then
  printf "Type the database name (%s) to continue: " "$target"
  read -r answer
  if [ "$answer" != "$target" ]; then
    echo "Cancelled. Nothing was changed."
    exit 1
  fi
fi

if [ -n "$database" ]; then
  # Create the database if needed; an existing one is fine.
  "${compose[@]}" exec -T postgres sh -c \
    'psql -U "$POSTGRES_USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = '"'"'$1'"'"'" | grep -q 1 || createdb -U "$POSTGRES_USER" "$1"' \
    sh "$target"
fi

echo "Restoring database '$target'"
"${compose[@]}" exec -T postgres sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$1" --clean --if-exists --no-owner --exit-on-error' \
  sh "$target" < "$dump"

if [ -n "$media_tar" ]; then
  mkdir -p "$host_dir"
  echo "Unpacking media into $host_dir/media"
  tar -C "$host_dir" -xf "$media_tar"
fi

echo "Restore finished. Start the app with 'make up' and check the Sources page."
