# ClipForge

ClipForge is a personal, single-user tool that turns long-form videos you are authorized to clip into short, captioned, vertical (9:16) clips for review. You review the clips, download the ones you keep, post them manually, and log the post links. It does not automate posting or engagement. See `docs/SRS.md` (what), `docs/PLAN.md` (order) and `docs/AGENTS.md` (how we work).

## Prerequisites
- Windows with WSL2, or Linux.
- Docker Desktop with WSL integration enabled and the NVIDIA GPU runtime (current NVIDIA driver on Windows).
- WSL settings: `%UserProfile%\.wslconfig` with `[wsl2]`, `memory=12GB`, `swap=8GB` and `networkingMode=mirrored` (mirrored networking lets containers reach Ollama running in WSL). Then run `wsl --shutdown` from Windows and restart Docker Desktop.
- Ollama installed in WSL with `gemma4:12b` pulled, running as a user service (see Ollama below).
- [uv](https://docs.astral.sh/uv/) (installs Python 3.12), and pnpm via `corepack enable`.

## Setup
```bash
cp .env.example .env
make up                     # builds and starts postgres, redis, api, worker, frontend
curl localhost:8000/api/health
```
Services (localhost only): API http://localhost:8000 (docs at `/docs`), frontend http://localhost:3000, Ollama http://localhost:11434, Postgres 5432, Redis 6379.

GPU worker (later phases): `docker compose --env-file .env -f infra/docker-compose.yml --profile gpu up -d worker-gpu`.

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
| `~/ClipForge/output/` | Kept clips are copied here. |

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
| `make up` / `down` / `logs` | Start (with build), stop, tail logs |
| `make migrate` | `alembic upgrade head` in the api container |
| `make fmt` | ruff fix + format |
| `make lint` | ruff, ruff format check, mypy, frontend lint/typecheck |
| `make test` | Backend unit tests, integration tests (starts postgres/redis), frontend tests |
| `make test-slow` | Also runs `slow`-marked tests |
| `make api-types` | Regenerate the frontend API client from the running API |

## Backend development
```bash
cd backend
uv sync
uv run pytest                      # unit tests
uv run ruff check . && uv run mypy
```
