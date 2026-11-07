# ADR 0005: Host-folder storage, inbox and non-root containers

Status: accepted (2026-11-07)

## Context
The owner wants to drop videos into a folder instead of uploading them (FR-SRC-07..09) and to find kept clips in an output folder (FR-REV-09). Inbox files must be moved, not copied: sources are often over 1 GB. Media previously lived in a Docker named volume, owned by root.

## Options considered
- **Keep the named volume, copy inbox files in:** doubles disk use temporarily and takes seconds to minutes per file.
- **Separate bind mounts for `media/`, `inbox/`, `output/`:** looks right but `rename(2)` returns `EXDEV` across mount points even on the same disk, so every import silently becomes a copy (observed in testing: a 1.3 GB file was copied).
- **One bind mount of the host root (`~/ClipForge` → `/data`):** `media/`, `inbox/` and `output/` share a mount, so import is an atomic rename.

## Decision
Bind-mount `${CLIPFORGE_HOST_DIR:-$HOME/ClipForge}` at `/data` in every backend container. Containers run as the host user (`CLIPFORGE_UID`/`CLIPFORGE_GID`, default 1000) so the owner can open and delete files from Windows Explorer. `make up` creates the folders first so Docker never creates them as root. A dedicated `inbox` service polls the inbox (no file-watcher dependency; inotify is unreliable across WSL/Windows boundaries anyway). The storage adapter keeps a copy-then-delete fallback on `EXDEV` and logs a warning.

## Consequences
- Import of a 1.3 GB file is an instant rename (verified: same inode).
- Media is visible on the host; deleting files by hand behind the app's back makes sources fail at their next stage (retry or delete).
- A crash between the rename and the DB commit can leave an orphan `media/sources/<id>/` folder with no row; nothing is lost. An orphan sweeper is deferred.
- The folders must not be split across mounts in future compose changes.
