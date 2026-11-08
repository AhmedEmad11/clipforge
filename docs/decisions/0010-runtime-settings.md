# 0010. Runtime settings, disk cleanup and operations

Status: accepted (2026-11-08)

## Context
Phase 6 (FR-SET-01, NFR-R3, NFR-U2) adds settings the owner can change in the UI without editing `.env` and restarting containers. Settings today come from environment variables through pydantic-settings, and `get_settings()` is `lru_cache`d, so every process reads the environment once. Tests rely on that cached object, and they clear it between tests. The same phase adds disk usage and cleanup, a system status endpoint and backups.

## Options considered
1. **Write to `.env` and restart.** Needs file access from the API container and a restart that kills running jobs. Rejected.
2. **Mutate the cached `Settings` object in each process.** Workers are separate processes, so they would never see an API change without a message channel. Rejected.
3. **Overrides in the database, layered over the environment when a job starts.** One small table, read with one query. Workers and the API see a change on the next job or request. Chosen.

## Decision
- Table `app_settings(key text primary key, value jsonb, created_at, updated_at)` (migration 0009). A row exists only while a value differs from the environment default; patching a key back to its default deletes the row, and reset deletes rows.
- `core/runtime_settings.py` (pure) defines which keys can be overridden (`SPECS`: label, help, kind, min/max, choices, note) and validates values. Rules: URL is http(s) without credentials; model names are non-empty and have no spaces; `highlight_top_n` 1 to 50; clip lengths 1 to 600 with min below max (checked against the values that would result); the three score weights are at least 0 and not all zero; agreement bonus 0 to 100; dedup threshold 0.05 to 1; `hook_seconds` 0 to 10; `whisper_device` auto/cuda/cpu; `default_language` en/ar; `render_default_layout` one of the three layouts; `caption_styles_enabled` a non-empty list of known preset ids. A patch is all-or-nothing and reports every problem at once (`422` with `errors`).
- `services/app_settings.effective_settings(session=None)` returns `get_settings().model_copy(update=overrides)`. It never mutates the cached object, so tests that use `get_settings()` or pass `Settings` explicitly are unaffected. Stored values are re-validated on read; an unknown or invalid row is ignored with a warning. If the table cannot be read (database down, migration not applied) the environment settings are returned and the problem is logged, so a worker never stops because of the settings table.
- Where it applies: `RunnerDeps`, `RenderDeps` and `HookDeps` build their `settings` with `effective_settings` as the default factory, and each job entrypoint creates fresh deps, so a job reads the settings **when it starts**. The API builds its services with `effective_settings(session)`. The inbox watcher reads them on every scan. A job already running keeps the values it started with. Stage timeouts, retry counts and the registry still come from the environment (they are operations settings, not owner settings).
- Read-only list endpoints (`GET /api/clips`, `GET /api/log`) use the environment settings: they use no overridable value, and the extra query would break the two-statement budget of NFR-P3.
- Overridable keys: Ollama URL and model; Whisper model, CPU model and device; default language; clip min/max; candidates per video; the three score weights, agreement bonus and overlap threshold; caption styles in rotation (`rotate_style` only cycles through enabled presets), default layout, hook seconds; auto-render.
- Changing the Whisper model never downloads anything. `GET /api/settings` returns `models_cached.whisper` (names found under `models_dir/whisper` with a `model.bin`) and a `warnings` entry for a model that is not cached; the download happens on the next transcription.
- Disk (NFR-R3): `GET /api/system/disk` classifies files under `sources/<id>/` (`original.*`, `audio.wav`, `signals.json`, `clips/**`, other) and reports totals and the free space of the media volume. `POST /api/sources/{id}/cleanup` deletes the extracted audio, and with `include_old_versions` the render versions that are not the clip's current one (rows and files). It never touches the original, current renders or the output folder, and answers `409` while any stage or render of the source is queued or running.
- A missing `audio.wav` is not an error: Transcribe and Analyze audio call `ensure_audio`, which runs the (idempotent, atomic) extraction first. This keeps cleanup safe without a new retry chain.
- `GET /api/system/status` adds queue depth, workers per queue, free disk and Ollama state to the health checks; `GET /api/health` keeps its shape.
- Backups: `scripts/backup.sh` and `scripts/restore.sh` (bash, no `eval`, argument arrays) use `pg_dump -Fc` / `pg_restore` inside the postgres container and `tar` for the media folder.

## Consequences
- The settings API has no authentication, like the rest of the app (single user, localhost, NFR-S).
- A running job keeps old values; a queued job sees the new ones.
- `.env` values are the defaults and stay valid; resetting a key returns to them.
- Cleanup of old versions deletes history; the UI must confirm it.
