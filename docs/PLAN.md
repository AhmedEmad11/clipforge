# Build Plan — ClipForge

Personal tool that turns long-form videos into short vertical clips ready for review, and logs every video and clip with the links where the owner posted them. Requirements live in `SRS.md`. Rules for the coding agent live in `AGENTS.md`.

**Stack:** FastAPI + PostgreSQL + Redis/RQ workers + ffmpeg / faster-whisper / UltraFace (ONNX) + Next.js (App Router, TypeScript, Tailwind, shadcn/ui), all running locally with Docker Compose. Highlight detection uses local Ollama (`gemma4:12b`) on the host. A manual Claude import covers harder cases.

**MVP definition:** the owner adds a source with its permission note and gets auto-rendered, captioned 9:16 clips. He reviews them (keep, reject, re-cut), downloads the kept ones, posts manually, and records the post links in the log.

---

## Phase 0 — Foundations (≈ 2–3 days)

**Goal:** an empty but production-shaped skeleton that boots with one command.

- Monorepo layout (see `AGENTS.md` §4): `backend/`, `frontend/`, `docs/`, `infra/`.
- `docker-compose.yml` with services `api`, `worker`, `postgres`, `redis`, `frontend`, and a `worker-gpu` service using the nvidia runtime (started by `make up` since Phase 2; remove its `deploy` block to run Whisper on CPU). Ollama runs on the host. Containers reach it through `host.docker.internal` with `extra_hosts: host-gateway`.
- Backend: FastAPI app factory, settings via `pydantic-settings`, SQLAlchemy 2.0 with Alembic, structlog logging.
- Health endpoint reporting db, redis and Ollama reachability.
- Worker: RQ worker image with ffmpeg installed and a no-op job round trip.
- Frontend: Next.js App Router with Tailwind, shadcn/ui, TanStack Query and an `openapi-typescript` client generated from the OpenAPI schema.
- No login. API and frontend bind to localhost (NFR-S2).
- `Makefile`: up, down, migrate, lint, test, test-slow, api-types.
- `.env.example`, README for WSL2 and Linux, including `ollama serve` and the `.wslconfig` memory note.
- ADR 0001: queue choice (Redis + RQ). ADR 0002: LLM strategy (local Gemma + manual Claude import).

**Exit criteria:** `docker compose up` brings everything up, a test job round-trips through the queue, health shows db/redis/ollama, and `make lint test` passes.

---

## Phase 1 — Sources and pipeline framework (≈ 3–4 days)

- Source creation by chunked upload (FR-SRC-01) and by URL download job (FR-SRC-02), with progress.
- Required `permission_type` and `permission_note` on every source (FR-SRC-03, NFR-C3).
- Probe stage with ffprobe (FR-SRC-04).
- **Pipeline framework:** `StageRun` table, stage registry, idempotent stage runner, retries and timeouts, retry-stage endpoint, status UI (FR-SRC-05, NFR-R1/R2).
- Delete source and its files with confirmation (FR-SRC-06).
- Inbox folder with permission subfolders, move on import, "Needs permission" list (FR-SRC-07..09). Media storage on a host folder.

**Exit criteria:** the owner can add a 1-hour file or URL with a permission note, see it probed, retry a failed stage, and delete it cleanly.

---

## Phase 2 — Transcription (≈ 3 days)

- Audio extraction stage (FR-TRN-01).
- faster-whisper stage with word timestamps and VAD. Default `large-v3-turbo` on GPU, CPU fallback `small` (FR-TRN-02/03). The source language (Arabic or English) is chosen by the owner and passed to Whisper, never auto-detected (FR-TRN-06); it can be changed with re-transcription (FR-TRN-07), and the inbox reads it from `ar/` or `en/` folders (FR-SRC-10).
- Store segments and words. Transcript viewer synced to the video player: clicking a word seeks the video (FR-TRN-04).
- Optional diarization behind a flag (FR-TRN-05). Can slip to Phase 6.
- Tests: timestamp parsing, and a small fixture audio file transcribed end to end (marked slow).

**Exit criteria:** a 60-minute English source produces an accurate, browsable transcript with word timing.

**Status (2026-11-08): done.** On the RTX 3060 a 60-minute source transcribes in about 3.3 minutes; the owner confirmed a real English video's transcript is good. Arabic was tried and found unusable with `large-v3-turbo`; it is deferred (SRS §8, §9).

---

## Phase 3 — Highlight detection (≈ 5–6 days)

- LLM provider interface and the Ollama/Gemma adapter with configurable URL and model (FR-HLT-09).
- Versioned prompt templates in `backend/app/prompts/` and one JSON schema for candidates, shared by Gemma and the Claude import (FR-HLT-07/08).
- English transcripts only for now; Arabic-aware prompts are deferred (SRS §8).
- Windowing of the transcript with overlap, then candidate proposal per window (FR-HLT-01).
- Boundary snapping and length enforcement (FR-HLT-02/03).
- Signal features: loudness peaks and speech rate. Combined score with configurable weights (FR-HLT-04).
- Merge, overlap dedup, agreement bonus and top-N (FR-HLT-05/06/12).
- GPU sequencing so Whisper and Gemma never overlap (FR-HLT-13).
- **Ask Claude:** prompt-bundle export (FR-HLT-10) and JSON import with validation, re-merge and re-render trigger (FR-HLT-11).
- Unit tests for snapping, scoring, dedup, agreement bonus and schema validation, plus a golden-file test against a mocked LLM.

**Exit criteria:** a source yields 15 scored, non-overlapping, well-bounded candidates recording origin, model and prompt version. A Claude import merges into the same list.

**Status (2026-11-08): done.** A 60-minute source yields 15 non-overlapping 23–58 s candidates (origin, model and prompt version recorded); a Claude import merged with a +10 agreement bonus. Timing on the RTX 3060: transcribe 197 s + detect_highlights 644 s ≈ 14 min (NFR-P1 is 15 min). About 7 min of that is the cold Gemma load in WSL, which varies from 2 to 7 min (ADR 0007).

---

## Phase 4 — Rendering (≈ 6–8 days, the hardest phase)

Build in this order, with a test clip after each step:

1. Frame-accurate cut plus loudness normalization (FR-RND-01/07).
2. `fit-blur` layout. It is simple and always works, so it is the safe fallback.
3. `auto-crop` with face tracking (UltraFace ONNX behind a `FaceDetector` port, SRS §9), smoothing (e.g. an exponential moving average plus a dead-zone) and center-crop fallback (FR-RND-02). Update 2026-11-11: the crop also resets at camera cuts and follows the active speaker within a shot (ADR 0008, SRS 0.13).
4. ASS caption generator from word timestamps, with 3 style presets, bundled OFL fonts and automatic style variation per batch (FR-RND-04/05/11). Arabic RTL captions (FR-RND-12) are deferred (SRS §8).
5. Hook overlay (FR-RND-06).
6. Export presets and per-platform duration warnings (FR-RND-08).
7. Clip versioning on re-render (FR-RND-09). Thumbnail (FR-RND-10).
8. `split` layout for two speakers (FR-RND-03, a should-have).

- Detection triggers auto-render of every surviving candidate (FR-RND-01).
- Tests: ASS generation (snapshot tests), crop-path smoothing (pure function), and ffmpeg argument building (no shell strings, NFR-S4).

**Exit criteria:** a finished detection run renders a 1080×1920 MP4 per candidate with smooth reframing, readable animated captions and a hook, in under 90 seconds on CPU for a 60-second clip.

**Status (2026-11-08): backend done, frontend pending.** All eight steps are built and tested (ADR 0008): render queue and `worker-render`, `clips`/`clip_versions` tables, auto-render after detection and Claude import, re-cut/retry/delete API with ranged playback. `split` is implemented (falls back to auto crop unless two people are on screen). A 60-second range of the owner's real source renders in 14.8 s on CPU (limit 90 s). The review UI for these clips is Phase 5.

---

## Phase 5 — Review queue and Log (≈ 5–6 days)

- Review queue with filters by source and status, sort by score (FR-REV-01).
- Player with Keep/Reject and optional reason (FR-REV-02).
- Trim by word or 0.1 s, edit hook and caption text, change layout/style, Re-cut to a new version (FR-REV-03/04).
- Downloads: single MP4 and batch ZIP (FR-REV-08). Kept clips copied to the output folder (FR-REV-09).
- Log page: videos and clips, status, notes, post links with platform/URL/date, auto `posted` status (FR-LOG-01 to 05).
- Should-haves: hook alternatives via Gemma (FR-REV-05), keyboard shortcuts (FR-REV-06), manual clip from transcript selection (FR-REV-07).

**Status (2026-11-08): backend done, UI pending.** Review queue API (one page in two queries, tested with 1,000 clips), keep/reject/notes, output folder copy/replace/remove, trimming context, hook alternatives job, manual clips, single and ZIP downloads, post links and the Log are built and tested (ADR 0009). The review and Log pages are not built yet.

**Exit criteria:** the owner can review 20 clips in about 15 minutes (NFR-U1), download the kept ones and log post links for them.

---

## Phase 6 — Hardening (≈ 2–3 days)

- Disk usage view and cleanup of intermediate files (NFR-R3).
- Error message review, so every failure says which stage and what to do (NFR-U2).
- Performance pass against NFR-P1/P2/P3.
- Backup script for Postgres plus the media folder.
- Settings page polish (FR-SET-01).
- Update all docs, and write a short "daily workflow" guide in `docs/WORKFLOW.md`.

**Status (2026-11-08): backend and ops done, UI pending.** Done and tested: runtime settings API with database overrides (ADR 0010, migration 0009), disk report and cleanup, automatic re-extraction of a missing WAV, error-message review with a test that scans for weak messages, performance pass and `PERFORMANCE.md` (P1 about 14 of 15 min, P2 about 16 of 90 s, P3 under 1 s), `scripts/backup.sh` and `restore.sh` with `make backup`/`make restore`, system status endpoint, `WORKFLOW.md`. Left: the Settings, Disk usage and System pages in the frontend, and the end-to-end run on a real source that closes the phase.

**Exit criteria:** the full loop runs end to end on a real source: source in, clips reviewed and downloaded, post links logged.

**Exit check (2026-11-08):** passed on a copy of the owner's real 18.5-minute English video. It was dropped in `inbox/own/en/` at 03:35:50, and all 10 clips were rendered by 03:42:51 with no manual step (transcribe 55 s, detect_highlights 189 s, renders ~10 s each). Then, in the real UI: two clips kept and one rejected with K/R (the kept ones were copied to `~/ClipForge/output/<video>/`), the kept-clips ZIP downloaded, and a YouTube Shorts link added on /log, which marked the clip `posted`. The test source was deleted afterwards. Note: deleting a source leaves its output-folder files (they are the owner's deliverables).

---

## Phase 7 — Campaigns (≈ 4–5 days)

Added by the owner on 2026-11-11 (SRS 0.12, §4.8).

- **7a Backend model and API:** `Campaign` and `CampaignFile` tables, `Source.campaign_id` and watermark override, version snapshot and rule-result columns (one migration). Campaign CRUD, file upload/download/delete with text extraction, watermark upload and settings, source linking, inbox `campaign/<name>/` auto-link (FR-CMP-01..06, FR-CMP-12).
- **7b Checklist and checks:** checklist JSON schema, pure rule evaluation in `core/campaign_rules.py`, Gemma checklist draft (prompt `campaign-checklist-v1`), checks after each render, Keep blocked until checked or overridden with a reason (FR-CMP-03, FR-CMP-09, FR-CMP-10).
- **7c Rendering and detection:** watermark overlay in the render filter graph with a snapshot per version; campaign rules and length limits in highlights-v3 and claude-bundle-v3 (FR-CMP-05, FR-CMP-07, FR-CMP-08).
- *Backend 7a-7c done 2026-11-11 (ADR 0011); frontend 7d follows.*
- **7d Frontend:** `/campaigns` list and detail (rules, files, checklist with draft, watermark with preview), campaign picker on import and the video page, Review rules panel with check results, manual-check ticks and override dialog, campaign filters in Review and Log (FR-CMP-11).

**Exit criteria:** with a real campaign that has a rules file and a watermark, a video dropped in `inbox/campaign/<name>/en/` produces clips within the campaign's length limits that carry the watermark on every frame. A clip that breaks a rule cannot be kept until it is overridden with a reason, and `make lint test` passes.

---

## Later phases

See `SRS.md` §8 for the "Possible later" list. None of it is scheduled.

| Phase | Scope |
|---|---|
| 8+ | Pick from SRS §8 after the MVP is used for a few weeks. |

---

## Milestones

| Milestone | Phases | Rough total |
|---|---|---|
| M1 — "It understands the video" | 0–2 | ~1.5 weeks |
| M2 — "It finds the moments" | 3 | ~1 week |
| M3 — "It makes clips" | 4 | ~1.5 weeks |
| M4 — "It reviews and logs" (MVP done) | 5–6 | ~1.5 weeks |

These estimates assume part-time work with a coding agent. Re-estimate after M1.

---

## Key risks and mitigations

| Risk | Mitigation |
|---|---|
| Reframing looks jittery or crops the wrong person | `fit-blur` fallback, smoothing plus dead-zone, a manual layout override per clip |
| Gemma picks weak moments | Manual Claude import path, signal-based scoring, agreement bonus, versioned prompts |
| GPU memory contention (Whisper vs Gemma on 12 GB) | Stages run sequentially (FR-HLT-13); the worker holds one GPU stage at a time |
| WSL/Docker memory too low for Whisper + Gemma | `.wslconfig` raised to 12 GB (done 2026-11-07, SRS §9) |
| CPU transcription is slow | CPU fallback model `small`, GPU profile, process overnight |
| Template-looking output gets less reach | Built-in style variation (FR-RND-05), with each hook written for that clip |
| Scope creep into a SaaS or tracker | Single-user only. Everything else is in SRS §8 and unscheduled. |

---

## Before starting Phase 0

Done: `.wslconfig` memory increase confirmed on 2026-11-07. Phase 0 exit criteria passed on 2026-11-07.
