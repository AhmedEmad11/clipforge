# 0004. Stage runner, retries and resumable uploads

## Context
Phase 1 needs idempotent pipeline stages (NFR-R1), capped retries with backoff and timeouts
(NFR-R2), a retry endpoint (FR-SRC-05) and chunked uploads of up to 10 GB (FR-SRC-01).

## Options considered
- Retries: RQ `Retry(interval=[...])` vs. our own re-enqueue. RQ's retry does not update our
  `StageRun` row, so the UI could not show "failed on attempt 1, retrying in 30 s".
- Upload state: separate `UploadSession` table vs. deriving it from `upload.part`.

## Decision
- One `stage_runs` row per (source, stage); a retry reuses the row. The worker entrypoint
  `app.workers.stages.run_stage` claims the row, runs the registered stage function, and records
  `done`, a re-queue with backoff (`queue.enqueue_in`, so the worker runs with `--with-scheduler`)
  or `failed` with a message that names the stage and the next step (NFR-U2).
- RQ job ids are `stage-{source_id}-{stage}-{attempt}`; the attempt suffix lets a running job
  schedule its own retry without clobbering itself. Stage errors that cannot be fixed by retrying
  (`StageError(retryable=False)`) fail immediately.
- A `running`/`queued` row whose RQ job is gone, failed or stopped counts as stale and may be
  retried; a live job gives 409.
- Upload progress is the size of `upload.part` (the file is the single source of truth, so a
  crash cannot desync a counter). `Source.size_bytes` holds the expected total. The final rename to
  `original.<ext>` is atomic.
- `Source.file_path` is stored relative to `CLIPFORGE_MEDIA_DIR`.
- Download uses yt-dlp as a library (SRS section 7). Redirect targets inside yt-dlp are not
  re-validated against the private-network rules; only the submitted host is (known limitation).

## Consequences
Adding a stage is one module plus a `StageDef` in `app/pipeline/stages/__init__.py`.
Workers must run with `--with-scheduler` for backoff delays to fire.
