# Software Requirements Specification — ClipForge

| Field | Value |
|---|---|
| Version | 0.1 (draft) |
| Owner | Ahmed Emad Mahfouz |
| Status | Draft — open questions in §9 must be answered before the related work starts |
| Related docs | `PLAN.md`, `AGENTS.md` |

---

## 1. Introduction

### 1.1 Purpose
This document specifies the requirements for **ClipForge**, a personal tool that turns long-form videos (podcasts, streams, interviews) into short vertical clips for paid clipping campaigns. Clips go to TikTok, YouTube Shorts and Instagram Reels.

### 1.2 Scope
ClipForge automates the full pipeline from a source video to clips ready to post: ingest, transcription, highlight detection, cutting, 9:16 reframing, burned-in captions, hook text and post metadata. It also tracks campaigns, posted clips, views and estimated earnings.

**In scope (MVP):**
- One user (the owner), running locally with Docker Compose.
- A **review queue**. Every clip is approved by the owner before export.
- **Manual posting.** The owner downloads approved clips and posts them himself, then records the posted URLs in ClipForge.

**Out of scope (MVP):**
- Multi-tenancy, sign-up, billing, teams.
- Automatic publishing to any platform. A later phase may use only the official APIs (§8).
- Any engagement automation: likes, comments, follows, view boosting. This is permanently out of scope (§6.5).
- Browser-automation posting or unofficial posting tools. Permanently out of scope.

### 1.3 Definitions

| Term | Meaning |
|---|---|
| Source | A long-form video that clips are cut from. |
| Campaign | A paid clipping program (e.g. on Whop Content Rewards or Clipping.net) with its own rates, caps and rules. |
| Candidate | A highlight segment the system proposes, not yet rendered or not yet approved. |
| Clip | A rendered vertical video made from a candidate. |
| Post | A record of a clip published on a social account, entered by the owner. |
| Hook | The on-screen text and opening line meant to stop the scroll in the first 1–2 seconds. |
| CPM | The campaign's pay rate per 1,000 views. |

### 1.4 Users
There is a single user: **the owner**, a technical user who runs the stack locally. No roles or permissions are needed in the MVP.

---

## 2. Overall description

### 2.1 Product perspective
ClipForge is a standalone system:

- **Backend:** Python 3.12 + FastAPI (REST API).
- **Workers:** a Redis-backed job queue running the media pipeline (ffmpeg, faster-whisper, MediaPipe, LLM calls).
- **Database:** PostgreSQL.
- **Media storage:** a local filesystem volume, behind a storage interface so S3-compatible storage can be added later.
- **Frontend:** Next.js (App Router, TypeScript) with Tailwind + shadcn/ui.
- **LLM:** reached through a provider-agnostic interface. The provider and model are set in config.

### 2.2 Operating environment
- Runs on the owner's desktop through Docker Compose (Windows with WSL2 or Linux).
- An NVIDIA GPU is **optional**. Transcription must work on CPU and use CUDA when it's available.
- Internet access is needed for LLM calls and for downloading sources from URLs.

### 2.3 Constraints
- All documentation, code comments and UI text are in English.
- Only the official, documented APIs of social platforms may be used (later phases only).
- The owner must be authorized to clip every source. ClipForge records which campaign authorizes each source.

### 2.4 Assumptions (to be confirmed, see §9)
- Campaigns usually provide source footage as a file or a direct link (Google Drive, Dropbox, YouTube).
- Clip length targets 20–60 seconds and can be configured per campaign.
- Source language is English at first. Arabic support is a later option.

---

## 3. System pipeline overview

```
Source (upload / URL)
  → Probe (ffprobe)            → metadata
  → Extract audio (ffmpeg)     → 16 kHz mono WAV
  → Transcribe (faster-whisper)→ segments + word timestamps
  → [optional] Diarize         → speaker turns
  → Detect highlights (LLM + signals) → scored candidates
  → Owner reviews candidates (approve / adjust / reject)
  → Render clip: cut → reframe 9:16 → captions → hook overlay → export presets
  → Generate metadata (caption, hashtags, title) per campaign rules
  → Owner downloads, posts manually, records post URL
  → Owner records view snapshots → earnings estimate + analytics
```

Each stage is an idempotent background job. Every stage writes its status and output to the database, so a failed stage can be retried without redoing earlier stages.

---

## 4. Functional requirements

Priority: **M** = must (MVP), **S** = should (MVP if time allows), **C** = could (later).

### 4.1 Campaigns (FR-CMP)

| ID | Requirement | Priority |
|---|---|---|
| FR-CMP-01 | The owner can create, edit and archive campaigns. | M |
| FR-CMP-02 | A campaign stores: name, platform/marketplace (free text plus a preset list), CPM (decimal, currency), minimum views for payout, max payout per clip, overall budget (optional), allowed target platforms (TikTok / Shorts / Reels), allowed viewer regions (free text), required hashtags, required mentions or tags, banned words, clip length range, deadline, source link(s), raw rules text, and notes. | M |
| FR-CMP-03 | The campaign's raw rules text can be parsed by the LLM into the structured fields of FR-CMP-02 as a **suggestion** that the owner confirms. The owner's confirmed values are the source of truth. | S |
| FR-CMP-04 | A campaign shows its totals: clips approved, clips posted, total recorded views, estimated earnings. | M |

### 4.2 Sources (FR-SRC)

| ID | Requirement | Priority |
|---|---|---|
| FR-SRC-01 | The owner can add a source by **uploading a file** (mp4, mov, mkv, webm) up to a configurable size limit (default 10 GB). Uploads are resumable or chunked. | M |
| FR-SRC-02 | The owner can add a source by **URL** (direct file, Google Drive share link, Dropbox link, YouTube link). Downloading runs as a background job and reports progress. | M |
| FR-SRC-03 | Every source must be linked to a campaign (the authorization record), or to "Own content" for videos the owner made. | M |
| FR-SRC-04 | The system probes each source and stores duration, resolution, fps, codecs and file size. | M |
| FR-SRC-05 | The source page shows each pipeline stage's status (queued, running, done, failed) with error details and a **Retry stage** action. | M |
| FR-SRC-06 | The owner can delete a source along with all its derived files. A confirmation is required. | M |

### 4.3 Transcription (FR-TRN)

| ID | Requirement | Priority |
|---|---|---|
| FR-TRN-01 | Audio is extracted to 16 kHz mono WAV. | M |
| FR-TRN-02 | faster-whisper transcribes with **word-level timestamps**. The model size is configurable (default `small` on CPU, `large-v3` on GPU). | M |
| FR-TRN-03 | Voice activity detection (VAD) filtering is on by default to reduce hallucinated text during silence. | M |
| FR-TRN-04 | The transcript is stored as segments and words (start, end, text, confidence) and can be viewed in the UI alongside the video. | M |
| FR-TRN-05 | Speaker diarization (pyannote) is optional and gated behind a config flag and a Hugging Face token. | S |
| FR-TRN-06 | The detected or selected language is stored. English is required. Other languages are best-effort. | M |

### 4.4 Highlight detection (FR-HLT)

| ID | Requirement | Priority |
|---|---|---|
| FR-HLT-01 | The transcript is split into overlapping windows that fit the LLM context. The LLM proposes candidate segments, each with start/end word indices, a title, a reason, and a suggested hook line. | M |
| FR-HLT-02 | Candidate boundaries snap to sentence or word boundaries. A clip must never start or end mid-word. | M |
| FR-HLT-03 | Candidate length must fall within the campaign's length range, or the global default of 20–60 seconds. | M |
| FR-HLT-04 | Each candidate gets a **score** from 0 to 100. The score combines the LLM's rating (hook strength, self-contained idea, payoff, controversy or surprise) with signal features (audio loudness peaks, speech rate, laughter if detectable). The weights are configurable. | M |
| FR-HLT-05 | Candidates that overlap a better-scored candidate by more than X% (default 50%) are removed. | M |
| FR-HLT-06 | The number of candidates per source is configurable (default 15). | M |
| FR-HLT-07 | All LLM prompts are stored as versioned template files, and each candidate records the prompt version and model that produced it. | M |
| FR-HLT-08 | The LLM output must be validated against a JSON schema. Invalid output is retried up to N times, then the stage fails with a clear error. | M |
| FR-HLT-09 | Banned words from the campaign are flagged on candidates that contain them. | S |

### 4.5 Review queue (FR-REV)

| ID | Requirement | Priority |
|---|---|---|
| FR-REV-01 | The review queue lists candidates across sources, filterable by campaign, source and status (`proposed`, `approved`, `rejected`, `rendered`, `exported`) and sortable by score. | M |
| FR-REV-02 | For each candidate the owner can preview the source segment in the browser, then approve, reject (optionally with a reason) or edit it. | M |
| FR-REV-03 | The owner can adjust start and end times in steps of one word or 0.1 seconds, with a live preview. | M |
| FR-REV-04 | The owner can edit the hook text and regenerate it through the LLM, getting 3 alternatives to pick from. | M |
| FR-REV-05 | Keyboard shortcuts cover approve, reject, next and previous. | S |
| FR-REV-06 | The owner can create a candidate manually by selecting a range in the transcript. | S |

### 4.6 Rendering (FR-RND)

| ID | Requirement | Priority |
|---|---|---|
| FR-RND-01 | Approving a candidate queues a render job. Rendering cuts the segment with frame-accurate re-encoding, not stream copy. | M |
| FR-RND-02 | **Reframe to 9:16 (1080×1920):** MediaPipe face detection runs on sampled frames, the crop window follows the active face with smoothing (no jitter), and the system falls back to a center crop when no face is found. | M |
| FR-RND-03 | Layout modes: `auto-crop` (default), `fit-blur` (the full 16:9 frame over a blurred fill) and `split` (two speakers stacked). The owner picks the mode per clip. | M (`split` = S) |
| FR-RND-04 | **Captions:** word-by-word or phrase-by-phrase animated captions are generated as an ASS subtitle file from the word timestamps and burned in. Caption text is editable before render. | M |
| FR-RND-05 | **Caption styles:** at least 3 presets (font, size, color, highlight color, position, uppercase on/off). To avoid template-identical output, the style can be set per clip or **varied automatically** across clips in a batch. | M |
| FR-RND-06 | **Hook overlay:** the hook text shows at the top for the first N seconds (default 3), with a configurable style. | M |
| FR-RND-07 | Audio is loudness-normalized (EBU R128, target around −14 LUFS). | M |
| FR-RND-08 | **Export presets:** H.264 + AAC MP4 at 1080×1920 and 30 fps, plus the source fps if it's 60, with per-platform max duration checks for TikTok, Shorts and Reels. | M |
| FR-RND-09 | Re-rendering a clip after edits creates a new **version**. Earlier versions are kept until the owner deletes them. | M |
| FR-RND-10 | A thumbnail or cover image is generated from a selectable frame. | S |
| FR-RND-11 | Optional end-card or watermark if a campaign requires one. | C |

### 4.7 Post metadata (FR-META)

| ID | Requirement | Priority |
|---|---|---|
| FR-META-01 | For each clip and target platform, the LLM generates a caption or description, hashtags, and a title (for Shorts). It always includes the campaign's required hashtags and mentions. | M |
| FR-META-02 | Metadata is editable and has a one-click **Copy** for each field. | M |
| FR-META-03 | Metadata is checked against platform length limits, which are stored in config, and against the campaign's banned words. | M |

### 4.8 Export and posting log (FR-POST)

| ID | Requirement | Priority |
|---|---|---|
| FR-POST-01 | The owner can download a clip (a single MP4) or a batch (a ZIP of the MP4s plus a metadata text file for each clip). | M |
| FR-POST-02 | The owner can register social **accounts** (platform, handle, niche, notes). | M |
| FR-POST-03 | The owner can record a **post** with clip version, account, platform, post URL, posted-at time, and whether it was submitted to the campaign (flag and timestamp). | M |
| FR-POST-04 | The system warns when the same clip version is posted twice to the same platform. | S |
| FR-POST-05 | A "To submit" list shows posts not yet submitted to their campaign. | M |

### 4.9 Views and earnings (FR-ERN)

| ID | Requirement | Priority |
|---|---|---|
| FR-ERN-01 | The owner can add **view snapshots** (views, optional likes/comments/shares, recorded-at) for each post, one at a time or in bulk from a pasted table. | M |
| FR-ERN-02 | Estimated earnings per post = `0` if views < campaign minimum, otherwise `min(views / 1000 × CPM, max payout per clip)`. | M |
| FR-ERN-03 | The owner can record actual payouts (amount, currency, date, campaign, note) and compare them with estimates. | M |
| FR-ERN-04 | The dashboard shows earnings by campaign and by period, views per post over time, and the top posts. | M |
| FR-ERN-05 | **Hook analytics:** views grouped by hook pattern, caption style, layout mode, clip length bucket and posting hour, so the owner can see what performs. | S |
| FR-ERN-06 | View counts for YouTube Shorts are fetched automatically through the YouTube Data API (read-only). | C (Phase 2) |

### 4.10 Settings (FR-SET)

| ID | Requirement | Priority |
|---|---|---|
| FR-SET-01 | Settings cover the LLM provider, model and API key (stored encrypted at rest or in env), the Whisper model, GPU on/off, default clip length, the default candidate count, caption style presets and scoring weights. | M |
| FR-SET-02 | A local single-user login (password set at first run) protects the UI even though the app is local. | M |

---

## 5. Data model (logical)

| Entity | Key fields |
|---|---|
| `Campaign` | id, name, marketplace, cpm, currency, min_views, max_payout_per_clip, budget, platforms[], regions, required_hashtags[], required_mentions[], banned_words[], min_len_s, max_len_s, deadline, rules_text, status |
| `Source` | id, campaign_id (nullable for own content), origin (`upload`/`url`), url, file_path, duration_s, width, height, fps, language, status |
| `PipelineRun` / `StageRun` | id, source_id, stage, status, attempts, started_at, finished_at, error, output_ref |
| `TranscriptSegment` | id, source_id, idx, start_s, end_s, text, speaker |
| `TranscriptWord` | id, segment_id, idx, start_s, end_s, text, prob |
| `Candidate` | id, source_id, start_s, end_s, title, reason, hook_text, llm_score, signal_score, score, status, prompt_version, model, reject_reason |
| `Clip` | id, candidate_id, version, layout_mode, caption_style, hook_style, file_path, duration_s, thumbnail_path, render_status |
| `ClipMetadata` | id, clip_id, platform, title, caption, hashtags[] |
| `SocialAccount` | id, platform, handle, niche, notes |
| `Post` | id, clip_id, account_id, platform, url, posted_at, submitted_at |
| `ViewSnapshot` | id, post_id, views, likes, comments, shares, recorded_at |
| `Payout` | id, campaign_id, amount, currency, paid_at, note |

All tables have `created_at` and `updated_at`. Money values are stored as `NUMERIC(12,4)` along with a currency code.

---

## 6. Non-functional requirements

### 6.1 Performance
- NFR-P1: For a 60-minute source on GPU, candidates should be ready within **15 minutes** of ingest finishing. CPU is best-effort and progress must be visible.
- NFR-P2: A 60-second clip should render in **under 90 seconds** on CPU.
- NFR-P3: Review queue pages load in under 1 second for 1,000 candidates.

### 6.2 Reliability
- NFR-R1: Pipeline stages are idempotent and can be retried. A worker crash must not corrupt the database or leave partial files marked as done.
- NFR-R2: Jobs have timeouts and a capped number of retries with backoff.
- NFR-R3: Disk usage per source is shown, and intermediate files (WAV, frame samples) can be cleaned up.

### 6.3 Maintainability
- NFR-M1: Each pipeline stage is a separate module with a clear input/output contract, testable without the queue.
- NFR-M2: The LLM, storage and transcription engine each sit behind an interface (ports and adapters).
- NFR-M3: Test coverage of at least 70% for the `core/` pipeline logic (boundary snapping, scoring, earnings formula, ASS generation).
- NFR-M4: Linting and formatting: ruff + mypy (strict on `core/`) for the backend, ESLint + Prettier + `tsc --noEmit` for the frontend.

### 6.4 Security and privacy
- NFR-S1: Secrets are kept only in `.env`, which is never committed. `.env.example` is kept up to date.
- NFR-S2: The API binds to localhost by default.
- NFR-S3: File uploads and URLs are validated (type, size, and no `file://` or internal-network URLs).
- NFR-S4: ffmpeg and other subprocess calls use argument lists, never shell strings.

### 6.5 Platform and campaign compliance (hard rules)
- NFR-C1: There is no code for automated likes, comments, follows, view inflation or account farming.
- NFR-C2: There is no browser automation or unofficial API for posting. Later phases use only official APIs.
- NFR-C3: Every source records its authorization (campaign or own content).
- NFR-C4: Output variation (FR-RND-05) is a built-in feature, so batches aren't template-identical.

### 6.6 Usability
- NFR-U1: The review flow lets the owner process 20 candidates in about 15 minutes.
- NFR-U2: Every error shown in the UI says which stage failed and what to do next.

---

## 7. External interfaces

| Interface | Use |
|---|---|
| ffmpeg / ffprobe (CLI) | Probing, audio extraction, cutting, scaling and cropping, subtitle burn-in, loudness normalization |
| faster-whisper | Transcription with word timestamps |
| pyannote.audio (optional) | Speaker diarization |
| MediaPipe | Face detection for reframing |
| LLM API (configurable) | Highlight detection, hooks, metadata, rules parsing |
| yt-dlp / HTTP download | Fetching sources from URLs the campaign provided |
| YouTube Data API v3 (Phase 2, read-only) | View counts for the owner's own Shorts |

---

## 8. Future phases (not MVP)
- **Phase 2:** automatic view fetching for YouTube Shorts. Instagram Insights is an option for Business/Creator accounts.
- **Phase 3:** official API publishing (YouTube Data API upload, TikTok Content Posting API after app audit, Instagram Graph API Reels), with a scheduled-post queue. Every post still needs owner approval.
- **Phase 4:** Arabic captions (RTL rendering in ASS) and B-roll or emoji overlays.

---

## 9. Open questions (owner to answer)
1. Which LLM provider and model should be the default? (Cost versus quality per highlight pass.)
2. Does the desktop have an NVIDIA GPU, and which model? This sets the default Whisper size and the render presets.
3. Which campaigns are first? Their rules decide the defaults for FR-CMP-02 (length, hashtags, regions).
4. Do any target campaigns give sources only as YouTube links? If so, confirm that downloading them is allowed under those campaigns' terms.
5. What currency should earnings be reported in (USD only, or USD plus EGP conversion)?
6. Is the local password login enough, or should the app be reachable from a phone on the LAN?
7. Should the final caption fonts be bundled (open-licensed fonts only) or use system fonts?
