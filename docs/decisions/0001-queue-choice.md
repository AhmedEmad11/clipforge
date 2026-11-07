# ADR 0001: Job queue choice

Status: accepted (2026-11-07)

## Context
ClipForge runs long, heavy, mostly sequential pipeline stages (ffmpeg, Whisper, LLM calls) for a single user on one machine. Stages must be idempotent and retryable (NFR-R1/R2). GPU stages must never run concurrently (SRS 2.2), so we need separate queues with one worker each. Operational weight should be minimal.

## Options considered
- **Redis + RQ**: tiny, synchronous, process-per-job (fork), named queues, simple retry and timeout, good CLI. Redis is already needed. No built-in async.
- **Celery**: most featureful (chords, beat, routing), but heavy configuration and many moving parts for one user.
- **Dramatiq**: clean API and good defaults; smaller community, also needs a broker. Few benefits over RQ here.
- **arq**: asyncio-native and light, but our stages are blocking subprocess/CPU work, so async brings little; less mature tooling.

## Decision
Use **Redis + RQ**. Queue `default` for CPU stages, queue `gpu` (reserved) for GPU stages, each consumed by its own worker container. StageRun status in Postgres is the source of truth for pipeline state; RQ is only the transport.

## Consequences
- Simple deployment: one extra Redis container, `rq worker <queue>`.
- GPU serialization is achieved by running a single `worker-gpu` process.
- No built-in workflow DAG; the pipeline runner (Phase 1) chains stages itself.
- Jobs must be importable functions with serializable arguments; heavy imports happen inside the job.
- Switching later is feasible because stages are plain functions behind `workers/jobs.py`.
