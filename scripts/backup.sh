#!/usr/bin/env bash
# Back up ClipForge: a Postgres dump (pg_dump -Fc) and, optionally, the media folder.
#
#   scripts/backup.sh [--dest DIR] [--host-dir DIR] [--no-media] [--exclude-renders]
#
# Output (timestamped, in --dest):
#   clipforge-YYYYmmdd-HHMMSS.dump         database (restore with scripts/restore.sh)
#   clipforge-YYYYmmdd-HHMMSS-media.tar    <host-dir>/media (skipped with --no-media)
set -euo pipefail

usage() {
  cat <<'USAGE'
Usage: scripts/backup.sh [options]

  --dest DIR          where backups go (default: $CLIPFORGE_BACKUP_DIR or ~/ClipForge/backups)
  --host-dir DIR      folder that holds media/ (default: $CLIPFORGE_HOST_DIR or ~/ClipForge)
  --no-media          database only
  --exclude-renders   archive media but skip rendered clips and extracted audio
                      (renders can be regenerated; originals and transcripts stay in the DB/media)
  -h, --help          show this help

The output folder (kept clips) and the inbox are not archived: they are plain files you can copy.
USAGE
}

script_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"

host_dir="${CLIPFORGE_HOST_DIR:-$HOME/ClipForge}"
dest="${CLIPFORGE_BACKUP_DIR:-$HOME/ClipForge/backups}"
with_media=1
exclude_renders=0

while [ $# -gt 0 ]; do
  case "$1" in
    --dest) dest="${2:?--dest needs a folder}"; shift 2 ;;
    --host-dir) host_dir="${2:?--host-dir needs a folder}"; shift 2 ;;
    --no-media) with_media=0; shift ;;
    --exclude-renders) exclude_renders=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

compose=(docker compose)
if [ -f "$repo_root/.env" ]; then
  compose+=(--env-file "$repo_root/.env")
fi
compose+=(-f "$repo_root/infra/docker-compose.yml")

if ! "${compose[@]}" ps --status running --services 2>/dev/null | grep -qx postgres; then
  echo "The postgres container is not running. Start it with 'make up', then run the backup again." >&2
  exit 1
fi

mkdir -p "$dest"
stamp="$(date +%Y%m%d-%H%M%S)"
dump="$dest/clipforge-$stamp.dump"
tmp_dump="$dump.partial"
trap 'rm -f -- "$tmp_dump" "${tmp_tar:-}"' EXIT

echo "Dumping database to $dump"
# POSTGRES_USER and POSTGRES_DB are read inside the container; nothing is interpolated here.
"${compose[@]}" exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "$tmp_dump"
if [ ! -s "$tmp_dump" ]; then
  echo "The database dump is empty. Check 'make logs' for postgres errors." >&2
  exit 1
fi
mv -- "$tmp_dump" "$dump"

size_of() { du -h -- "$1" | cut -f1; }
echo "  database: $(size_of "$dump")"

if [ "$with_media" -eq 1 ]; then
  if [ ! -d "$host_dir/media" ]; then
    echo "No media folder at $host_dir/media; skipping the media archive." >&2
  else
    tar_file="$dest/clipforge-$stamp-media.tar"
    tmp_tar="$tar_file.partial"
    excludes=()
    if [ "$exclude_renders" -eq 1 ]; then
      excludes=(
        --exclude='media/sources/*/clips'
        --exclude='media/sources/*/audio.wav'
        --exclude='media/sources/*/audio.tmp.wav'
      )
    fi
    echo "Archiving $host_dir/media to $tar_file"
    # MP4 does not compress, so a plain tar is faster and no bigger than gzip.
    tar -C "$host_dir" "${excludes[@]}" -cf "$tmp_tar" media
    mv -- "$tmp_tar" "$tar_file"
    echo "  media: $(size_of "$tar_file")"
  fi
fi

echo "Done. Backups are in $dest"
