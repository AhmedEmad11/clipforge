# Build Plan — ClipForge

Personal tool that turns long-form videos into short vertical clips for paid clipping campaigns. Requirements live in `SRS.md`. Rules for the coding agent live in `AGENTS.md`.

**Stack:** FastAPI + PostgreSQL + Redis/RQ workers + ffmpeg / faster-whisper / MediaPipe + Next.js (App Router, TypeScript, Tailwind, shadcn/ui), all running locally with Docker Compose.

**MVP definition:** the owner adds a source and gets scored candidates. He reviews and approves them, renders captioned 9:16 clips with hooks, downloads them with their metadata, posts manually, logs posts and views, and sees estimated earnings per campaign.

---

## Phase 0 — Foundations (≈ 2–3 days)

**Goal:** an empty but production-shaped skeleton that boots with one command.

- Monorepo layout (see `AGENTS.md` §4): `backend/`, `frontend/`, `docs/`, `infra/`.
- `docker-compose.yml` with services `api`, `worker`, `postgres`, `redis` and `frontend`, plus an optional `worker-gpu` profile.
- Backend: FastAPI app factory, settings via `pydantic-settings`, SQLAlchemy 2.0 with Alembic, health endpoint, structured logging.
- Worker: RQ worker image with ffmpeg installed and a sample no-op job.
- Frontend: Next.js app with shadcn/ui, layout shell, API client generated from the OpenAPI schema (`openapi-typescript`).
- Local single-user auth: first-run password setup, session cookie (FR-SET-02).
- CI-like local checks: `make lint test` (ruff, mypy, pytest, eslint, tsc).
- `.env.example`, README with setup steps for Windows (WSL2) and Linux.

**Exit criteria:** `docker compose up` brings everything up, login works, a test job round-trips through the queue, and all checks pass.

---

## Phase 1 — Campaigns and sources (≈ 3–4 days)

- Campaign CRUD (FR-CMP-01/02/04, with totals stubbed at first).
- Social accounts CRUD (FR-POST-02). It's small, so doing it here unblocks later work.
- Source creation by chunked upload (FR-SRC-01) and by URL download job (FR-SRC-02), with progress.
- Source linked to a campaign or to "Own content" (FR-SRC-03).
- Probe stage with ffprobe (FR-SRC-04).
- **Pipeline framework:** `StageRun` table, stage registry, idempotent stage runner, retries and timeouts, retry-stage endpoint, status UI (FR-SRC-05, NFR-R1/R2).
- Delete source and its files (FR-SRC-06).

**Exit criteria:** the owner can add a 1-hour file or URL, see it probed, retry a failed stage, and delete it cleanly.

---

## Phase 2 — Transcription (≈ 3 days)

- Audio extraction stage (FR-TRN-01).
- faster-whisper stage with word timestamps and VAD, model chosen by config or GPU detection (FR-TRN-02/03/06).
- Store segments and words, and add the transcript viewer synced to the video player: clicking a word seeks the video (FR-TRN-04).
- Optional diarization behind a flag (FR-TRN-05). Can slip to Phase 6.
- Tests: timestamp parsing, and a small fixture audio file transcribed end to end (marked slow).

**Exit criteria:** a 60-minute English source produces an accurate, browsable transcript with word timing.

---

## Phase 3 — Highlight detection (≈ 4–5 days)

- LLM provider interface plus the first adapter, configurable (open question 1 in SRS §9).
- Versioned prompt templates in `backend/app/prompts/` and a JSON schema for candidates (FR-HLT-07/08).
- Windowing of the transcript with overlap, then candidate proposal per window (FR-HLT-01).
- Boundary snapping to sentence or word edges and length enforcement (FR-HLT-02/03).
- Signal features from the audio: loudness (RMS/LUFS) peaks and speech rate. Then the combined score with configurable weights (FR-HLT-04).
- Overlap de-duplication and top-N selection (FR-HLT-05/06).
- Banned-word flags (FR-HLT-09).
- Unit tests for snapping, scoring, de-duplication and schema validation, plus a golden-file test against a mocked LLM.

**Exit criteria:** a source yields 15 scored, non-overlapping, well-bounded candidates, and every candidate records its prompt version and model.

---

## Phase 4 — Review queue UI (≈ 4 days)

- Queue page with filters, sort by score, and status chips (FR-REV-01).
- Candidate detail page: segment preview, approve or reject with a reason (FR-REV-02).
- Trim controls by word or in 0.1-second steps with live preview (FR-REV-03).
- Hook editor plus "Regenerate 3 alternatives" (FR-REV-04).
- Keyboard shortcuts (FR-REV-05) and manual candidate creation from a transcript selection (FR-REV-06).

**Exit criteria:** the owner can review 20 candidates in about 15 minutes (NFR-U1).

---

## Phase 5 — Rendering (≈ 6–8 days, the hardest phase)

Build in this order, with a test clip after each step:

1. Frame-accurate cut plus loudness normalization (FR-RND-01/07).
2. `fit-blur` layout. It's simple and always works, so it's the safe fallback.
3. `auto-crop` with MediaPipe face tracking, smoothing (e.g. an exponential moving average plus a dead-zone) and center-crop fallback (FR-RND-02).
4. ASS caption generator from word timestamps, with 3 style presets and automatic style variation per batch (FR-RND-04/05).
5. Hook overlay (FR-RND-06).
6. Export presets and per-platform duration checks (FR-RND-08).
7. Clip versioning on re-render (FR-RND-09). Thumbnail frame picker (FR-RND-10).
8. `split` layout for two speakers (FR-RND-03, a should-have).

- Tests: ASS generation (snapshot tests), crop-path smoothing (pure function), and ffmpeg argument building (no shell strings, NFR-S4).

**Exit criteria:** an approved candidate renders a 1080×1920 MP4 with smooth reframing, readable animated captions and a hook, in under 90 seconds on CPU for a 60-second clip.

---

## Phase 6 — Metadata, export, post log, earnings (≈ 4–5 days)

- Per-platform metadata generation with the campaign's required hashtags and mentions, plus validation and copy buttons (FR-META-01/02/03).
- Single download and batch ZIP export with metadata text files (FR-POST-01).
- Post logging, duplicate-post warning, and the "To submit" list (FR-POST-03/04/05).
- View snapshots, entered one at a time or pasted in bulk (FR-ERN-01).
- Earnings formula with tests for the edge cases: below the minimum, exactly at the cap, above the cap (FR-ERN-02).
- Payouts and estimate-versus-actual (FR-ERN-03).
- Dashboard (FR-ERN-04), then hook analytics (FR-ERN-05).
- Optional: LLM parsing of a campaign's rules text (FR-CMP-03).

**Exit criteria:** the full loop runs end to end on a real campaign: source in, clips posted, views logged, earnings shown.

---

## Phase 7 — Hardening (≈ 2–3 days)

- Disk usage view and cleanup of intermediate files (NFR-R3).
- Error message review, so every failure says which stage and what to do (NFR-U2).
- Performance pass against NFR-P1/P2/P3.
- Backup script for Postgres plus the media folder.
- Update all docs, and write a short "daily workflow" guide in `docs/WORKFLOW.md`.

---

## Later phases (after the MVP is used for a few weeks)

| Phase | Scope |
|---|---|
| 8 | YouTube Data API view fetching (read-only) for the owner's Shorts. |
| 9 | Official API publishing with an approval gate: YouTube first, then Instagram Graph API, then TikTok after app audit. |
| 10 | Arabic and RTL captions, B-roll and emoji overlays, smarter scoring trained on the owner's own view data. |

---

## Milestones

| Milestone | Phases | Rough total |
|---|---|---|
| M1 — "It understands the video" | 0–2 | ~1.5 weeks |
| M2 — "It finds the moments" | 3–4 | ~2 weeks |
| M3 — "It makes postable clips" | 5 | ~1.5 weeks |
| M4 — "It tracks the money" (MVP done) | 6–7 | ~1.5 weeks |

These estimates assume part-time work with a coding agent. Re-estimate after M1.

---

## Key risks and mitigations

| Risk | Mitigation |
|---|---|
| Reframing looks jittery or crops the wrong person | `fit-blur` fallback, smoothing plus dead-zone, a manual layout override per clip |
| LLM picks weak moments | Signal-based scoring, versioned prompts, hook analytics feeding back into prompt changes |
| CPU transcription is slow | Smaller default model, GPU profile, process overnight |
| Template-looking output gets less reach | Built-in style variation (FR-RND-05), with each clip's hook written for that clip |
| Scope creep into a SaaS | Single-user only. Multi-tenancy is explicitly out of scope (SRS §1.2). |

---

## Before starting Phase 0

The agent must get the owner's answers to the open questions in `SRS.md` §9, or at least questions 1 and 2.
