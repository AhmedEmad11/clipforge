# ClipForge

ClipForge is a personal, single-user tool that turns long-form videos you are authorized to clip into short, captioned, vertical (9:16) clips for review. You review the clips, download the ones you keep, post them manually, and log the post links. It does not automate posting or engagement. See `docs/SRS.md` (what), `docs/PLAN.md` (order) and `docs/AGENTS.md` (how we work).

## Prerequisites
- Windows with WSL2, or Linux.
- Docker Desktop with WSL integration enabled and the NVIDIA GPU runtime (current NVIDIA driver on Windows).
- WSL settings: `%UserProfile%\.wslconfig` with `[wsl2]`, `memory=12GB`, `swap=8GB` and `networkingMode=mirrored` (mirrored networking lets containers reach Ollama running in WSL). Then run `wsl --shutdown` from Windows and restart Docker Desktop.
- Ollama installed in WSL with `gemma4:12b` pulled, running as a user service (see Ollama below).
- `git` and `make`.
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12), and pnpm via `corepack enable`.

## Setup
```bash
cp .env.example .env
make build                  # first time and after code changes: builds the images, then starts
make up                     # starts postgres, redis, api, workers, frontend (no rebuild)
curl localhost:8000/api/health
```
Services (localhost only): API http://localhost:8000 (docs at `/docs`), frontend http://localhost:3000, Ollama http://localhost:11434, Postgres 5432, Redis 6379.

GPU worker: `worker-gpu` runs the `gpu` queue (transcription) and starts with `make up`. One-time downloads, both metered-internet sized:
- the worker-gpu image installs faster-whisper and the CUDA 12 / cuDNN 9 wheels (about 1.1 GB, once per image rebuild that changes the lockfile);
- the first transcription downloads the Whisper model into `~/ClipForge/models/whisper` (`large-v3-turbo`, about 1.6 GB; the CPU fallback `small` is about 0.5 GB). It is reused afterwards.

Render worker: `worker-render` runs the `render` queue (ffmpeg and face detection; ADR 0008). It reuses the `worker-gpu` image, so no extra download, and it needs no GPU. After detection every kept candidate is rendered automatically; without this service the clips stay `queued`. Rendering settings are in `.env.example`.

No NVIDIA GPU: delete the `deploy:` block of `worker-gpu` in `infra/docker-compose.yml` (or set `CLIPFORGE_WHISPER_DEVICE=cpu`). With `auto`, ClipForge then uses the CPU model `small`. CPU transcription of an hour of audio is slow, so run it overnight. The spoken language (English or Arabic) is chosen per source; the default is `CLIPFORGE_DEFAULT_LANGUAGE=en`, and inbox files can go in `ar/` or `en/` folders. Whisper unloads Ollama's models before loading on the GPU, and the GPU worker runs one job at a time, so Whisper and Gemma never share VRAM.

Try the queue:
```bash
curl -X POST localhost:8000/api/jobs/ping -H 'content-type: application/json' -d '{"payload":"hi"}'
curl localhost:8000/api/jobs/<job_id>
```

## Folders: inbox, media, output
`make up` creates `~/ClipForge/` (override with `CLIPFORGE_HOST_DIR`) and bind-mounts it into the containers, which run as your user (`CLIPFORGE_UID`/`CLIPFORGE_GID`, default 1000):

| Folder | Purpose |
|---|---|
| `~/ClipForge/inbox/` | Drop videos here. Files are imported once they stop changing, then moved into `media/` (FR-SRC-07, FR-SRC-09). |
| `~/ClipForge/media/` | App storage for sources (`sources/<id>/...`). Do not edit by hand. |
| `~/ClipForge/output/` | Kept and posted clips are copied here as `<video name>/<NN>-<title>.mp4` (FR-REV-09). Rejected clips never appear. Re-cutting a kept clip replaces its file. |

Inbox subfolders set the permission (FR-SRC-08): `inbox/own/` is your own content, `inbox/campaign/<name>/` is campaign or creator permission with note `<name>`, `inbox/other/<note>/` is `other` with note `<note>`. Files anywhere else are listed on the Videos page as "Needs permission" until you set one. Unsupported files stay in place and are listed with the reason.

From Windows Explorer the folder is `\\wsl$\<distro>\home\<user>\ClipForge`. Keep it on the WSL filesystem (not `/mnt/c`): inbox and media must share a filesystem so import is a rename, not a copy of a multi-GB file.

## Ollama
Ollama runs in WSL (not in Docker), so the already-downloaded `gemma4:12b` in `~/.ollama` is reused and no Ollama image is pulled. It runs as a systemd user service, `~/.config/systemd/user/ollama.service`, with:

```
Environment=OLLAMA_HOST=0.0.0.0:11434
Environment=OLLAMA_MAX_LOADED_MODELS=1
Environment=OLLAMA_NUM_PARALLEL=1
Environment=OLLAMA_KEEP_ALIVE=2m
Environment=OLLAMA_FLASH_ATTENTION=1
Environment=OLLAMA_KV_CACHE_TYPE=q8_0
```

Enable it with `systemctl --user enable --now ollama`. Containers reach it at `http://host.docker.internal:11434` (override with `DOCKER_OLLAMA_URL` in `.env`). See `docs/decisions/0002-llm-strategy.md`.

## Make targets
| Target | What it does |
|---|---|
| `make up` / `down` / `logs` | Start (no rebuild), stop, tail logs |
| `make build` | Rebuild images (`SERVICES="api worker"` for some), then start. The frontend installs from the host pnpm store, so only packages missing there are downloaded |
| `make migrate` | `alembic upgrade head` in the api container |
| `make fmt` | ruff fix + format |
| `make lint` | ruff, ruff format check, mypy, frontend lint/typecheck |
| `make test` | Backend unit tests, integration tests (starts postgres/redis), frontend tests |
| `make test-slow` | Also runs `slow`-marked tests |
| `make api-types` | Regenerate the frontend API client from the running API |
| `make backup` | Back up Postgres and the media folder (see Backup and restore) |
| `make restore DUMP=<file>` | Restore a backup (asks for confirmation) |

## Settings, disk and system status
Most tuning is done in the app (Settings page, backed by `GET/PATCH /api/settings`, `POST /api/settings/reset`). Values are stored in the database and override the `CLIPFORGE_*` defaults in `.env`; a change applies to the next job (`docs/decisions/0010-runtime-settings.md`). `GET /api/system/disk` shows disk use per source, `POST /api/sources/{id}/cleanup` frees regenerable files, and `GET /api/system/status` reports queues, workers, free disk and Ollama.

## Backup and restore
```bash
make backup                                 # ~/ClipForge/backups/clipforge-<stamp>.dump + -media.tar
make backup BACKUP_ARGS="--no-media"        # database only
make backup BACKUP_ARGS="--exclude-renders" # media without renders and extracted audio
make restore DUMP=~/ClipForge/backups/clipforge-<stamp>.dump MEDIA=~/ClipForge/backups/clipforge-<stamp>-media.tar
```
`scripts/backup.sh --help` lists the options (`--dest`, `--host-dir`; `CLIPFORGE_BACKUP_DIR` sets the default folder). The postgres container must be running. `scripts/restore.sh DUMP --database NAME` restores into another database so you can inspect a backup without touching live data. Restore asks you to type the database name first. Output and inbox folders are plain files and are not archived. Daily use is described in `docs/WORKFLOW.md`; measured speed in `docs/PERFORMANCE.md`.

## Landing page
`landing/` is a static page (no build step, no external requests) with install instructions, live at https://clipforge-pearl-two.vercel.app. The Vercel project `clipforge` uses `landing` as its root directory and redeploys on every push to `main`. If the setup steps above change, update `landing/index.html` too.

## Backend development
```bash
cd backend
uv sync
uv run pytest                      # unit tests
uv run ruff check . && uv run mypy
```
