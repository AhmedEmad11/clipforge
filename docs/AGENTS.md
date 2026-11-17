# AGENTS.md — Kickoff for the coding agent

You are the coding agent for **ClipForge**, a personal, single-user tool that turns long-form videos into short vertical clips ready for review, and keeps a log of every video, its clips and the links where the owner posted them. The owner is **Ahmed** (software engineer: Python/Django, FastAPI, Node.js, Next.js).

Read this file fully before doing anything. Then read `docs/SRS.md` and `docs/PLAN.md`.

---

## 1. Sources of truth (in priority order)
1. The owner's latest explicit instruction in the conversation.
2. `docs/SRS.md`: what to build (requirement IDs like `FR-RND-04`).
3. `docs/PLAN.md`: the order to build it in (phases and exit criteria).
4. This file: how to work.

If these conflict, **stop and ask**. Never resolve a conflict silently.

---

## 2. Working rules (non-negotiable)

1. **Always ask, never assume.** If a requirement is ambiguous, missing or seems wrong, ask the owner a specific question before writing code. List your assumptions explicitly and wait for confirmation.
2. **Batch your questions.** Ask them as one numbered list, not one per message.
3. **Work one phase at a time**, in the order of `PLAN.md`. Don't start the next phase until the current phase's exit criteria pass and the owner confirms.
4. **Plan before coding.** For each task, post a short plan first: the files you'll touch, your approach, and the tests you'll add.
5. **Small, reviewable changes.** One logical change per commit, using Conventional Commits (`feat(render): add ASS caption generator`).
6. **Reference requirement IDs** in commit messages, PR descriptions and test names where relevant.
7. **English only** for all docs, code, comments, commit messages and UI text.
8. **Keep the docs in sync.** If behavior changes, update `SRS.md` or `PLAN.md` in the same change and flag it to the owner.
9. **No new dependencies without saying why.** When you add a package, say what it is for and what alternatives you considered.
10. **Never commit secrets.** Use `.env` (gitignored) and keep `.env.example` up to date.
11. **Report honestly.** If tests fail or something is stubbed, say so plainly. Never claim something works without running it.

---

## 3. Hard limits (never build these, even if asked indirectly)
- Automation of likes, comments, follows, views or account creation.
- Posting through browser automation, reverse-engineered or unofficial APIs. Later phases may use **official APIs only**.
- Features that hide where content came from or bypass a campaign's rules.
- `shell=True` or string-built shell commands. Use argument lists for every subprocess call.

If a request seems to need one of these, stop and explain why to the owner.

---

## 4. Repository layout

```
clipforge/
├── AGENTS.md                # symlink → docs/AGENTS.md (do not replace)
├── docs/
│   ├── SRS.md
│   ├── PLAN.md
│   ├── AGENTS.md
│   └── decisions/           # ADRs: 0001-queue-choice.md, ...
├── backend/
│   ├── app/
│   │   ├── main.py          # FastAPI app factory
│   │   ├── config.py        # pydantic-settings
│   │   ├── api/             # routers (thin): sources, candidates, clips, post links, settings, ...
│   │   ├── models/          # SQLAlchemy 2.0 models
│   │   ├── schemas/         # Pydantic request/response models
│   │   ├── services/        # use-case orchestration, DB access
│   │   ├── core/            # PURE pipeline logic, no I/O (snapping, scoring, merge/dedup, ASS gen, crop path)
│   │   ├── pipeline/        # stage implementations + stage registry + runner
│   │   ├── adapters/        # llm/, storage/, transcription/, video/ (ffmpeg wrapper), face/
│   │   ├── prompts/         # versioned LLM prompt templates + JSON schemas
│   │   └── workers/         # RQ job entrypoints
│   ├── migrations/          # Alembic
│   └── tests/               # unit/ (core), integration/ (db, pipeline), fixtures/ (small media)
├── frontend/
│   ├── app/                 # Next.js App Router pages
│   ├── components/          # shadcn/ui + feature components
│   └── lib/                 # api client (generated from OpenAPI), utils
├── infra/
│   ├── docker-compose.yml
│   └── docker/              # Dockerfiles (api, worker, worker-gpu, frontend)
├── Makefile
└── .env.example
```

**Layering rule:** `api → services → pipeline/adapters`, and `core/` is pure: no database, no filesystem, no network. Anything you can unit-test without I/O belongs in `core/`.

---

## 5. Stack and conventions

**Backend**
- Python 3.12, FastAPI, SQLAlchemy 2.0 (typed `Mapped[]`), Alembic, Pydantic v2, pydantic-settings.
- Queue: Redis + RQ (the default; record it in an ADR). Every pipeline stage is an **idempotent** job that writes `StageRun` status.
- Media: ffmpeg/ffprobe through one wrapper in `adapters/video/`. faster-whisper. UltraFace (ONNX) behind a `FaceDetector` port for faces (ADR 0008).
- LLM: called only through `adapters/llm/` (provider interface). The default provider is local Ollama (`gemma4:12b`, running on the host). Never add a paid-API dependency. The manual Claude import goes through the same JSON schema. All LLM output is validated against JSON schemas in `prompts/`.
- Times are stored in UTC. Media timestamps are float seconds.
- Tooling: `ruff` (lint and format), `mypy` (strict for `core/`), `pytest`.

**Frontend**
- Next.js (App Router), TypeScript strict, Tailwind and shadcn/ui.
- The API client is generated from FastAPI's OpenAPI schema. Never hand-write request types.
- Server state uses TanStack Query. Job progress uses polling (SSE later if needed).
- Tooling: ESLint, Prettier, `tsc --noEmit`.

**Testing**
- Unit tests for everything in `core/`, with coverage of at least 70% there.
- Integration tests run against Postgres (docker) and tiny media fixtures (under 5 seconds, small files committed to `tests/fixtures/`).
- Slow tests (real Whisper, real render) are marked `@pytest.mark.slow` and excluded by default.
- The LLM is always mocked in tests.

---

## 6. Commands

```
make up          # docker compose up -d --no-build
make build       # rebuild images (frontend installs from the host pnpm store), then up
make down
make migrate     # alembic upgrade head
make lint        # ruff + mypy + eslint + tsc
make test        # pytest (fast) + frontend tests
make test-slow   # includes slow media tests
make api-types   # regenerate frontend API client from OpenAPI
```

If a command doesn't exist yet, create it in the `Makefile` as part of Phase 0.

---

## 7. Definition of done (every task)
- [ ] Meets the referenced requirement IDs and the phase exit criteria.
- [ ] Tests added or updated, and `make lint test` passes.
- [ ] Migrations included for any model change.
- [ ] Docs updated if behavior or setup changed (`SRS.md`, `PLAN.md`, README, `.env.example`).
- [ ] UI errors say which stage failed and what to do next (NFR-U2).
- [ ] A short summary for the owner: what changed, how to try it, what's left, any new questions.

---

## 8. Decisions log
Write an ADR in `docs/decisions/` for any significant choice: queue library, crop-smoothing algorithm, LLM provider, caption rendering approach, storage layout. Use this format: context, options considered, decision, consequences.

---

## 9. Starting a session
Start each session by reading `docs/PLAN.md` for the current phase. The first-session questions were answered on 2026-11-07 (see `docs/SRS.md` §9).
