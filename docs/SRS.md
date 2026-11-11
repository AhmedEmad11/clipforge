# Software Requirements Specification — ClipForge

| Field | Value |
|---|---|
| Version | 0.14 |
| Owner | Ahmed Emad Mahfouz |
| Status | Approved scope (2026-11-07) |
| Related docs | `PLAN.md`, `AGENTS.md` |

**Changelog**
- 0.14 (2026-11-11): FR-CMP-05 trims transparent padding from the watermark image (render and preview) before scaling, so the width percentage applies to the visible logo; a fully transparent image is skipped with a version warning.
- 0.13 (2026-11-11): FR-RND-02 now follows camera cuts and the active speaker. The crop jumps (no pan) on every camera cut found by an ffmpeg scene-score pass, and inside a shot it frames the person who is talking, judged from mouth movement between sampled frames, instead of the largest face at the first sample. New settings `follow_active_speaker`, `scene_cut_threshold` and `face_sample_fps` (default raised from 3 to 6). See ADR 0008, update 2026-11-11.
- 0.12 (2026-11-11): Campaigns come back in a narrow form (§4.8, FR-CMP-01..12): a campaign holds rules (free text plus attached files), an editable rules checklist that Gemma can draft, and one image watermark that is always visible in its clips and can be overridden per video. Sources link to a campaign from the inbox `campaign/<name>/` folder or the import form. Campaign rules feed highlight detection (prompts highlights-v3 and claude-bundle-v3) and its length limits. Every rendered clip of a campaign source is checked against the checklist, and a failed check blocks Keep until the owner overrides it with a reason. Earnings, payouts and campaign totals stay in §8. Campaign links are stored, never fetched, and nothing is submitted automatically.
- 0.11 (2026-11-08): Owner feedback on the first real clips. FR-HLT-02/03: clips snap to whole sentences (from Whisper's punctuation, not its segments) and never end while the speaker is mid-sentence; a clip may run up to `clip_overrun_s` (default 10 s) past the maximum to let the last sentence finish. FR-RND-06: the on-screen headline is the clip's subject (its title), not its first sentence. Prompts are now highlights-v2, claude-bundle-v2 and hooks-v2. Whisper gets a punctuated style hint (setting `whisper_style_hint`) so transcripts keep full stops for sentence snapping.
- 0.10 (2026-11-08): Phase 6 backend (ADR 0010). FR-SET-01 detailed: settings are stored in the database over the environment defaults, validated, resettable, and read when a job starts. NFR-R3 detailed: per-source disk breakdown, cleanup of the extracted audio and (optionally) old render versions, refused while work is queued or running; a missing `audio.wav` is re-extracted automatically. Added a system status endpoint and backup/restore scripts. Measured performance is recorded in `PERFORMANCE.md`.
- 0.9 (2026-11-08): Phase 5 backend (ADR 0009). FR-REV-09 clarified: a clip that is `posted` keeps its file in the output folder (only `to_review` and `rejected` clips have none). Clip times are stored to the millisecond and clips shorter than 1 s are refused (FR-REV-03).
- 0.8 (2026-11-08): Phase 4 rendering. FR-RND-02 now names a face detector port with UltraFace RFB-320 (ONNX, MIT) as the default implementation instead of MediaPipe, because MediaPipe is a few hundred MB of downloads on a metered connection (§9). Rendering runs on its own `render` queue and `worker-render` service. See ADR 0008.
- 0.7 (2026-11-08): Arabic deferred. The owner judged Arabic transcripts from `large-v3-turbo` unusable and chose to focus the MVP on English. The language field, inbox `ar/`/`en/` folders, re-transcription and the RTL transcript viewer stay as built, but Arabic transcript quality, Arabic highlight prompts and Arabic captions (FR-RND-12) are out of MVP scope (§8, §9).
- 0.6 (2026-11-07): Source language is chosen, not detected. Arabic and English are supported (§2.4). FR-TRN-06 rewritten: the language is picked per source and passed to Whisper, with no auto-detect and no English-only check (`require_english` and `language_reject_probability` removed, `default_language` added). New FR-SRC-10 (inbox `ar/` and `en/` language folders) and FR-TRN-07 (change the language and re-transcribe). Arabic RTL captions moved from "later" to FR-RND-12. Accepted Arabic accuracy trade-off with `large-v3-turbo` (§9).
- 0.5 (2026-11-07): Phase 2 backend. FR-TRN-06 rejects confidently non-English audio (setting `require_english`, default on). Transcription runs on the `gpu` queue, `condition_on_previous_text` is off, and Ollama is asked to unload its models before Whisper loads on CUDA (FR-HLT-13). Models cache in `~/ClipForge/models` (ADR 0006).
- 0.4 (2026-11-07): Added the inbox folder (FR-SRC-07..09) and the output folder for kept clips (FR-REV-09). Media storage moves to a host folder so inbox files are moved, not copied.
- 0.3 (2026-11-07): Default Whisper model changed to `large-v3-turbo` (smaller download, faster, less VRAM). GPU worker uses CUDA libraries from pip on the shared Python image (ADR 0003). `.wslconfig` memory increase confirmed.
- 0.2 (2026-11-07): Scope reduced. Campaigns, earnings, analytics, post metadata, social accounts and login removed. Added local Gemma highlight detection plus manual Claude import, automatic rendering before review, and a video/clip log with manual post links. Open questions replaced by resolved decisions (§9).
- 0.1: Initial draft.

---

## 1. Introduction

### 1.1 Purpose
This document specifies the requirements for **ClipForge**, a personal tool that takes a long-form video (podcast, stream, interview) and outputs vertical clips ready for review. It also keeps a log of all videos and clips, where the owner manually enters the links where he posted each clip.

### 1.2 Scope
ClipForge automates the path from a source video to reviewed clips: ingest, transcription, highlight detection, cutting, 9:16 reframing, burned-in captions and hook text. Every candidate is rendered automatically. The owner then reviews the clips (keep, reject or re-cut), downloads the kept ones and posts them himself. He records the post links in the log.

**In scope (MVP):**
- One user (the owner), running locally with Docker Compose. No login. The API and the frontend bind to localhost only.
- Automatic rendering of every surviving candidate, then a **review queue** of rendered clips.
- **Manual posting.** The owner posts clips himself and enters the links in the log.

**Out of scope (MVP):**
- Multi-tenancy, sign-up, billing, teams, login.
- Automatic publishing to any platform. A later phase may use only official APIs (§8).
- Any engagement automation: likes, comments, follows, view boosting. This is permanently out of scope (§6.5).
- Browser-automation posting or unofficial posting tools. Permanently out of scope.
- Paid LLM APIs. The owner only has a Claude subscription, so no feature may require an API key.

### 1.3 Definitions

| Term | Meaning |
|---|---|
| Source | A long-form video that clips are cut from. |
| Candidate | A highlight segment the system proposes. Every surviving candidate is rendered automatically. |
| Clip | A rendered vertical video made from a candidate. Each re-cut creates a new version. |
| Post link | A URL where the owner posted a clip, entered by hand, tagged with a platform. |
| Hook | The on-screen text shown in the first seconds of a clip to stop the scroll. |
| Origin | Where a candidate came from: `gemma` (local model), `claude_import` (manual import) or `manual` (owner selection). |
| Prompt bundle | A file the owner downloads per source and pastes into Claude Code ("Ask Claude"). |

### 1.4 Users
There is a single user: **the owner**, a technical user who runs the stack locally. No roles or permissions are needed.

---

## 2. Overall description

### 2.1 Product perspective
ClipForge is a standalone system:

- **Backend:** Python 3.12 + FastAPI (REST API).
- **Workers:** a Redis-backed job queue running the media pipeline (ffmpeg, faster-whisper, face detection, LLM calls).
- **Database:** PostgreSQL.
- **Media storage:** a host folder (default `~/ClipForge/media`, next to `inbox/` and `output/`), behind a storage interface so S3-compatible storage can be added later.
- **Frontend:** Next.js (App Router, TypeScript) with Tailwind + shadcn/ui.
- **LLM:** a provider interface in `adapters/llm/`. The default provider is local **Ollama** running on the host (not containerized) with model `gemma4:12b`. Containers reach it at a configurable URL (default `http://host.docker.internal:11434`). A manual "Ask Claude" path covers better-quality picks without any API (§4.4).

### 2.2 Operating environment
- Runs on the owner's desktop through Docker Compose (Windows with WSL2, or Linux).
- GPU: NVIDIA RTX 3060 12 GB. Transcription uses CUDA when available and falls back to CPU.
- Whisper and Gemma share the GPU memory, so they run **sequentially**, never concurrently.
- Internet access is needed only for downloading sources from URLs.

### 2.3 Constraints
- All documentation, code comments and UI text are in English.
- Only the official, documented APIs of social platforms may be used (later phases only).
- The owner must be authorized to clip every source. ClipForge records the permission type and a note for each source.
- No paid API keys are required anywhere.

### 2.4 Assumptions
- Source language is Arabic or English, chosen per source (inbox language folder or form); default English.
- Default clip length is 20–60 seconds.

---

## 3. System pipeline overview

```
Source (upload / URL)
  → Probe (ffprobe)                 → metadata
  → Extract audio (ffmpeg)          → 16 kHz mono WAV
  → Transcribe (faster-whisper)     → segments + word timestamps
  → [optional] Diarize              → speaker turns
  → Detect highlights (Gemma)       → scored candidates
      (a campaign source adds its rules and length limits to the prompt)
      [optional, any time after transcription: Claude import
       → re-runs merge/dedup and renders the new candidates]
  → Auto-render clips: cut → reframe 9:16 → captions → hook overlay → campaign watermark → export
  → Campaign rule checks (campaign sources only)
  → Owner reviews (keep / reject / re-cut)
  → Owner downloads, posts manually, enters links in the log
```

Each stage is an idempotent background job. Every stage writes its status and output to the database, so a failed stage can be retried without redoing earlier stages.

---

## 4. Functional requirements

Priority: **M** = must (MVP), **S** = should (MVP if time allows), **C** = could (later).

### 4.1 Sources (FR-SRC)

| ID | Requirement | Priority |
|---|---|---|
| FR-SRC-01 | The owner can add a source by **uploading a file** (mp4, mov, mkv, webm) up to a configurable size limit (default 10 GB). Uploads are chunked. | M |
| FR-SRC-02 | The owner can add a source by **URL** (direct file, Google Drive share link, Dropbox link, YouTube link). Downloading runs as a background job and reports progress. | M |
| FR-SRC-03 | Every source requires an authorization: `permission_type` (`own_content`, `campaign_or_creator_permission`, `other`) and a required short free-text `permission_note` (e.g. a campaign name or link). A source cannot be saved without both. | M |
| FR-SRC-04 | The system probes each source and stores duration, resolution, fps, codecs and file size. | M |
| FR-SRC-05 | The source page shows each pipeline stage's status (queued, running, done, failed) with error details and a **Retry stage** action. | M |
| FR-SRC-06 | The owner can delete a source along with all its derived files. A confirmation is required. | M |
| FR-SRC-07 | **Inbox folder.** The app watches a host folder (default `~/ClipForge/inbox`) and imports supported video files dropped into it once they stop changing (size and modification time stable). Partial, hidden and Windows `Zone.Identifier` files are ignored. Upload and URL remain available. | M |
| FR-SRC-08 | **Inbox permission by subfolder.** `inbox/own/` → `own_content` (note: "Own content (inbox/own)"); `inbox/campaign/<name>/` → `campaign_or_creator_permission` with note `<name>`; `inbox/other/<note>/` → `other` with note `<note>`. Files anywhere else in the inbox are **not** imported automatically: the app lists them as "Needs permission" and imports one when the owner sets its permission type and note (FR-SRC-03 still applies: no source exists without both). | M |
| FR-SRC-09 | An imported inbox file is **moved** (not copied) into app storage, so the inbox empties itself. Deleting the source deletes the file. Unsupported files stay in the inbox and are listed with the reason. | M |
| FR-SRC-10 | **Inbox language folder.** An optional `ar/` or `en/` folder (case-insensitive) directly after the permission folder sets the source language: `inbox/own/ar/x.mp4`, `inbox/campaign/<name>/ar/x.mp4`, `inbox/other/<note>/en/x.mp4`. Without one, the language is the default (English). Other nested folders are ignored as before. A manually imported file takes its language from the import form. The inbox `README.txt` explains this. | M |

### 4.2 Transcription (FR-TRN)

| ID | Requirement | Priority |
|---|---|---|
| FR-TRN-01 | Audio is extracted to 16 kHz mono WAV. | M |
| FR-TRN-02 | faster-whisper transcribes with **word-level timestamps**. The model and device are configurable. Default: `large-v3-turbo` on GPU, with CPU fallback to `small`. `large-v3` can be selected for better non-English accuracy. | M |
| FR-TRN-03 | Voice activity detection (VAD) filtering is on by default to reduce hallucinated text during silence. | M |
| FR-TRN-04 | The transcript is stored as segments and words (start, end, text, confidence) and shown in the UI, synced to the video player: clicking a word seeks the video. | M |
| FR-TRN-05 | Speaker diarization (pyannote) is optional and gated behind a config flag and a Hugging Face token. | S |
| FR-TRN-06 | **Language is chosen per source, never auto-detected.** Supported: Arabic (`ar`) and English (`en`). The language is set when the source is created (upload form, URL form, inbox folder per FR-SRC-10, or the inbox manual-import form) and defaults to English (setting `default_language`, env `CLIPFORGE_DEFAULT_LANGUAGE`). The stored language is passed to Whisper. Whisper's own detected language and probability are kept only in the transcribe stage output for debugging and never overwrite the chosen language. There is no English-only check. | M |
| FR-TRN-07 | The owner can change a source's language on the video page. If transcription has already run (done or failed), the change asks for confirmation and re-runs the Transcribe stage, replacing the transcript. If transcription has not started, the language is only saved. The change is refused with a clear message while a stage is running. | M |

### 4.3 Highlight detection (FR-HLT)

| ID | Requirement | Priority |
|---|---|---|
| FR-HLT-01 | The transcript is split into overlapping windows that fit the LLM context. The LLM proposes candidate segments, each with start/end word indices, a title, a reason, and a suggested hook line. | M |
| FR-HLT-02 | Candidate boundaries snap to transcript segments, then to whole sentences: sentence ends come from the transcript punctuation, because Whisper segments often stop at a comma. A clip never ends while the speaker is mid-sentence, and never starts or ends mid-word. Only a single sentence longer than the whole limit is cut, at a clause end if possible. | M |
| FR-HLT-03 | Candidate length falls within the configured range (default 20–60 seconds), except that a clip may run up to `clip_overrun_s` past the maximum (default 10 s) so its last sentence can finish. If the sentence still has not ended by then, the clip ends at the previous sentence end. | M |
| FR-HLT-04 | Each candidate gets a **score** from 0 to 100. The score combines the LLM rating (hook strength, self-contained idea, payoff, surprise) with signal features (audio loudness peaks, speech rate). The weights are configurable. | M |
| FR-HLT-05 | Candidates from all origins merge into one list. A candidate that overlaps a better-scored candidate by more than X% (default 50%) is removed, keeping the higher score. | M |
| FR-HLT-06 | The number of candidates kept per source is configurable (default top 15). | M |
| FR-HLT-07 | All LLM prompts are stored as versioned template files. Each candidate records its `origin` (`gemma`, `claude_import`, `manual`), the model, and the prompt version. | M |
| FR-HLT-08 | LLM output (Gemma or Claude import) must be validated against the same JSON schema. Invalid Gemma output is retried up to N times, then the stage fails with a clear error. An invalid import is rejected with the validation errors shown. | M |
| FR-HLT-09 | The default automatic provider is local Ollama (`gemma4:12b`) on the host, reached at a configurable URL (default `http://host.docker.internal:11434`). No paid API key is ever required. | M |
| FR-HLT-10 | **Ask Claude, export:** per source, the owner can download a prompt bundle file containing the timestamped transcript with word indices, Gemma's picks for reference, instructions, and the exact JSON schema. | M |
| FR-HLT-11 | **Ask Claude, import:** the owner uploads the JSON file returned by Claude Code on the source page. It is validated (FR-HLT-08) and stored as `claude_import` candidates. The merge/dedup re-runs and new candidates are rendered automatically. The app never calls Claude automatically or in the background. | M |
| FR-HLT-12 | A candidate proposed by more than one origin (overlap above the dedup threshold) gets a configurable agreement bonus on its score. | M |
| FR-HLT-13 | Whisper and Gemma never run on the GPU at the same time. Stages that use the GPU run sequentially. | M |

### 4.4 Rendering (FR-RND)

| ID | Requirement | Priority |
|---|---|---|
| FR-RND-01 | Every candidate that survives merge/dedup and top-N is **rendered automatically**, with no pre-render approval. Rendering cuts the segment with frame-accurate re-encoding, not stream copy. | M |
| FR-RND-02 | **Reframe to 9:16 (1080×1920):** a face detector (behind a port, so it can be swapped; the default implementation is UltraFace RFB-320 on onnxruntime) runs on sampled frames (default 6 per second, setting `face_sample_fps`) and the system falls back to a center crop when no face is found. **Camera cuts:** the clip range is scanned for cuts with ffmpeg's scene score (setting `scene_cut_threshold`, default 0.3); the clip is split into shots, and tracking, smoothing and the dead-zone follower restart at every cut, so the crop jumps to the right position on the cut frame and never pans across a cut. **Active speaker** (setting `follow_active_speaker`, default on): within a shot, faces are tracked by position and each gets a mouth-activity signal (frame difference of the lower face region minus a share of the upper region, smoothed over about 1.2 s). The shot starts on the most active face in its first 1.5 s (the largest face when nobody talks) and changes subject only when another face's activity clearly dominates for at least 1.2 s, with a cooldown so it does not ping-pong. A change between faces more than half a crop width apart is a jump; a closer one is a fast pan. Otherwise the crop follows its face with smoothing (no jitter, slow follow speed). With `follow_active_speaker` off, each shot follows its largest face. | M |
| FR-RND-03 | Layout modes: `auto-crop` (default), `fit-blur` (the full 16:9 frame over a blurred fill, the fallback layout) and `split` (two speakers stacked). The owner can change the mode per clip. | M (`split` = S) |
| FR-RND-04 | **Captions:** word-by-word or phrase-by-phrase animated captions are generated as an ASS subtitle file from the word timestamps and burned in. Caption text is editable. | M |
| FR-RND-05 | **Caption styles:** at least 3 presets (font, size, color, highlight color, position, uppercase on/off). The style can be set per clip or **varied automatically** across clips in a batch. | M |
| FR-RND-06 | **Headline overlay:** a short headline naming the clip's **subject** (by default the candidate title, written by the LLM as a 3–8 word on-screen headline, not the clip's first sentence) shows at the top for the first N seconds (default 3), with a configurable style. The owner can edit it per clip. | M |
| FR-RND-07 | Audio is loudness-normalized (EBU R128, target around −14 LUFS). | M |
| FR-RND-08 | **Export:** H.264 + AAC MP4 at 1080×1920 and 30 fps (60 fps if the source is 60), with per-platform max-duration warnings for TikTok, Shorts and Reels. | M |
| FR-RND-09 | Re-cutting a clip creates a new **version**. Earlier versions are kept until the owner deletes them. | M |
| FR-RND-10 | A thumbnail or cover image is generated from a selectable frame. | S |
| FR-RND-11 | Caption fonts are bundled with the app and open-licensed (OFL). System fonts are not used. | M |
| FR-RND-12 | **Arabic captions.** Clips from Arabic sources get Arabic burned-in captions: right-to-left text with correct letter shaping, rendered with a bundled OFL Arabic-capable font (FR-RND-11). The caption presets (FR-RND-05) must work for both scripts, and English words inside Arabic text keep their reading order. **Deferred (2026-11-08): not in the MVP; see §8.** | Later |

### 4.5 Review (FR-REV)

Review happens after rendering. Statuses: `to_review`, `kept`, `rejected`, `posted`.

| ID | Requirement | Priority |
|---|---|---|
| FR-REV-01 | The review queue lists rendered clips, filterable by source and status and sortable by score. | M |
| FR-REV-02 | The owner can play a clip in the browser, then **Keep** or **Reject** it (optionally with a reason). | M |
| FR-REV-03 | The owner can adjust start and end times in steps of one word or 0.1 seconds. | M |
| FR-REV-04 | The owner can edit the hook text and caption text and change the layout and caption style, then **Re-cut**, which renders a new clip version (FR-RND-09). | M |
| FR-REV-05 | "Regenerate 3 hook alternatives" uses Gemma and lets the owner pick one. | S |
| FR-REV-06 | Keyboard shortcuts cover keep, reject, next and previous. | S |
| FR-REV-07 | The owner can create a clip manually by selecting a range in the transcript (`origin = manual`). | S |
| FR-REV-08 | The owner can download a single clip MP4 or a batch ZIP of MP4s. | M |
| FR-REV-09 | **Output folder.** When the owner keeps a clip, its MP4 is copied to a host folder (default `~/ClipForge/output/<video name>/`). Rejected clips never land there. Re-cutting a kept clip replaces its file there. A `posted` clip keeps its file. | M |

### 4.6 Log (FR-LOG)

| ID | Requirement | Priority |
|---|---|---|
| FR-LOG-01 | A log page lists all videos (sources) and their clips. | M |
| FR-LOG-02 | Each clip has a status (`to_review`, `kept`, `rejected`, `posted`) and free-text notes. | M |
| FR-LOG-03 | Each clip can have **any number of post links**. Each link has a platform (`tiktok`, `youtube_shorts`, `instagram_reels`, `other`), a URL and a posted date. | M |
| FR-LOG-04 | URLs are validated as http or https. All links are entered manually. | M |
| FR-LOG-05 | A clip's status becomes `posted` when its first link is added. The owner can still change the status afterwards. | M |

### 4.7 Settings (FR-SET)

| ID | Requirement | Priority |
|---|---|---|
| FR-SET-01 | Settings cover the Ollama URL and model, the Whisper model, CPU model and device, default language, default clip length (min and max), candidate count (1 to 50), scoring weights (including the agreement bonus and overlap threshold), caption style presets (which ones the auto-variation cycles through), default layout, hook duration and auto-render. Values are validated (weights at least 0 and not all zero, min below max, http(s) URL, non-empty model names), stored in the database over the environment defaults, can be reset one by one or all, and take effect when the next job starts. Changing the Whisper model does not download anything; the UI warns when the chosen model is not cached and the download happens on the next transcription. | M |

### 4.8 Campaigns (FR-CMP)

A campaign is a reusable profile for videos the owner clips under one brief (for example a campaign on a clipping website). It holds the brief's rules and the watermark its clips must carry. Submitting to the campaign's website stays manual (NFR-C2).

| ID | Requirement | Priority |
|---|---|---|
| FR-CMP-01 | **Campaign entity:** name (unique, case-insensitive), optional link (http or https; stored and shown, **never fetched**), optional deadline, status (`active`/`ended`), notes, and free-text rules. Create, edit, list and view. A campaign with linked videos cannot be deleted; the owner sets it to `ended` instead. | M |
| FR-CMP-02 | **Rules files:** the owner attaches any number of files to a campaign (PDF, TXT, MD, PNG, JPG, WEBP; up to 20 MB each). They are stored with the campaign and can be viewed, downloaded and removed. Text from TXT and MD files is used for FR-CMP-03 and FR-CMP-08. PDFs and images are kept for reference only: extracting PDF text needs a new dependency, and adding one invalidates the shared dependency layer of the Docker images (including the ~1.1 GB GPU extra) on a metered connection, so the owner pastes the important PDF text into the rules field for now. | M |
| FR-CMP-03 | **Rules checklist:** each campaign has an editable checklist: minimum and maximum clip length, watermark required, captions required, banned words or phrases, and free-form manual checks (items the owner ticks per clip). The owner can ask Gemma to **draft** the checklist from the rules text and extracted file text; the draft is validated against a JSON schema and only saved when the owner confirms it. The rules have no fixed format, so every field can be left empty. | M |
| FR-CMP-04 | **Linking videos:** a source has an optional campaign. A video dropped in `inbox/campaign/<name>/` links to the campaign of that name, which is created (active, empty rules) if it does not exist. The upload and URL forms have a campaign picker, and the video page can change it. The permission note (FR-SRC-03) stays required and defaults to the campaign name. | M |
| FR-CMP-05 | **Watermark:** a campaign has at most one watermark image (PNG or WEBP with transparency, or JPG; up to 5 MB) with a position (`top_left`, `top_center`, `top_right`, `bottom_left`, `bottom_center`, `bottom_right`), a width as a percentage of the frame width (default 20%), opacity (default 0.85) and a margin in pixels (default 40). It is burned into **every frame** of the clip, above the captions and headline. The campaign page shows a preview on a sample 9:16 frame. Transparent padding around the logo is trimmed automatically (alpha above 8) before scaling and placing, in the render and in the preview, so the width percentage applies to the visible logo; an image with nothing visible is skipped with a version warning. | M |
| FR-CMP-06 | **Per-video override:** a source can use the campaign watermark (default), its own watermark image and settings, or none. | M |
| FR-CMP-07 | Each clip version records the watermark image and settings it was rendered with. Changing a watermark does not re-render existing clips; the next re-cut uses the current one. | M |
| FR-CMP-08 | **Rules feed detection:** for a campaign source, highlight detection adds the campaign rules (text plus extracted file text, trimmed to a token budget) to the Gemma prompt and the Claude bundle, and uses the checklist's length limits in place of the default clip length. The sentence overrun (FR-HLT-03) never goes past the campaign maximum. Videos without a campaign keep prompts highlights-v2 and claude-bundle-v2. | M |
| FR-CMP-09 | **Rule checks:** every rendered version of a campaign source's clip is checked against the checklist: length within limits, watermark present when required, captions present when required, no banned word in the spoken words, captions or headline, and every manual check ticked. Results (pass or fail with a reason per rule) are stored on the version and shown in Review. | M |
| FR-CMP-10 | **Failed checks block Keep:** Keep (button, shortcut and API) is refused while any check fails; a version that has not finished rendering counts as unchecked. The owner can override with a required reason; the override and reason are stored on the version and shown in the Log. A re-cut runs the checks again, and the override does not carry over. A campaign with an empty checklist never blocks. | M |
| FR-CMP-11 | Review and Log show each clip's campaign and can filter by campaign. Review shows the campaign rules and files in a side panel. | M |
| FR-CMP-12 | Campaign files and watermarks live under the media folder and are included in backups. | M |

---

## 5. Data model (logical)

| Entity | Key fields |
|---|---|
| `Source` | id, origin (`upload`/`url`), url, file_path, permission_type, permission_note, duration_s, width, height, fps, language, status, campaign_id (nullable), watermark_mode (`campaign`/`custom`/`none`), custom watermark path and settings |
| `Campaign` | id, name, link, deadline, status (`active`/`ended`), notes, rules_text, checklist (JSON), watermark path and settings |
| `CampaignFile` | id, campaign_id, filename, content_type, size, path, extracted_text |
| `StageRun` | id, source_id, stage, status, attempts, started_at, finished_at, error, output_ref |
| `TranscriptSegment` | id, source_id, idx, start_s, end_s, text, speaker |
| `TranscriptWord` | id, segment_id, idx, start_s, end_s, text, prob |
| `Candidate` | id, source_id, start_s, end_s, title, reason, hook_text, origin (`gemma`/`claude_import`/`manual`), model, prompt_version, llm_score, signal_score, score, agreement (bool) |
| `Clip` | id, source_id, candidate_id (nullable), status (`to_review`/`kept`/`rejected`/`posted`), reject_reason (Phase 5), notes |
| `ClipVersion` | id, clip_id, version, start_s, end_s, layout (`auto_crop`/`fit_blur`/`split`), caption_style, hook_text, caption_overrides, thumbnail_time_s, render_status (`queued`/`running`/`done`/`failed`), progress, error, output_path, thumbnail_path, width, height, fps, duration_s, warnings, render_seconds, watermark (snapshot), rule_results (JSON), manual_checks (JSON), rules_override_reason |
| `PostLink` | id, clip_id, platform (`tiktok`/`youtube_shorts`/`instagram_reels`/`other`), url, posted_at, created_at |

All tables have `created_at` and `updated_at`. Times are stored in UTC.

---

## 6. Non-functional requirements

### 6.1 Performance
- NFR-P1: For a 60-minute source on the RTX 3060, candidates should be ready within **15 minutes** of ingest finishing. CPU is best-effort and progress must be visible.
- NFR-P2: A 60-second clip should render in **under 90 seconds** on CPU.
- NFR-P3: The review queue loads in under 1 second for 1,000 clips.

### 6.2 Reliability
- NFR-R1: Pipeline stages are idempotent and can be retried. A worker crash must not corrupt the database or leave partial files marked as done.
- NFR-R2: Jobs have timeouts and a capped number of retries with backoff.
- NFR-R3: Disk usage per source is shown (original, audio, signals, renders, other, plus free space), and intermediate files (the extracted WAV; optionally superseded render versions) can be cleaned up. Cleanup never touches the original, current renders or the output folder, and is refused while a stage or render of that source is queued or running. A stage that needs the WAV recreates it when missing.

### 6.3 Maintainability
- NFR-M1: Each pipeline stage is a separate module with a clear input/output contract, testable without the queue.
- NFR-M2: The LLM, storage and transcription engine each sit behind an interface (ports and adapters).
- NFR-M3: Test coverage of at least 70% for the `core/` pipeline logic (boundary snapping, scoring, merge/dedup, ASS generation).
- NFR-M4: Linting and formatting: ruff + mypy (strict on `core/`) for the backend, ESLint + Prettier + `tsc --noEmit` for the frontend.

### 6.4 Security and privacy
- NFR-S1: Secrets are kept only in `.env`, which is never committed. `.env.example` is kept up to date.
- NFR-S2: The API and the frontend bind to localhost only. With no login, this is the app's protection.
- NFR-S3: File uploads and URLs are validated (type, size, and no `file://` or internal-network URLs).
- NFR-S4: ffmpeg and other subprocess calls use argument lists, never shell strings.

### 6.5 Platform and compliance (hard rules)
- NFR-C1: There is no code for automated likes, comments, follows, view inflation or account farming.
- NFR-C2: There is no browser automation or unofficial API for posting. Later phases use only official APIs.
- NFR-C3: Every source records its authorization: a permission type and a required note (FR-SRC-03).
- NFR-C4: Output variation (FR-RND-05) is a built-in feature, so batches aren't template-identical.

### 6.6 Usability
- NFR-U1: The review flow lets the owner process 20 clips in about 15 minutes.
- NFR-U2: Every error shown in the UI says which stage failed and what to do next.

---

## 7. External interfaces

| Interface | Use |
|---|---|
| ffmpeg / ffprobe (CLI) | Probing, audio extraction, cutting, scaling and cropping, subtitle burn-in, loudness normalization |
| faster-whisper | Transcription with word timestamps |
| pyannote.audio (optional) | Speaker diarization |
| UltraFace RFB-320 (ONNX, MIT) via onnxruntime | Face detection for reframing (FR-RND-02) |
| Ollama HTTP API (host, `gemma4:12b`) | Highlight detection and hook alternatives |
| Claude Code (manual, via files) | Prompt bundle out, JSON file in. No API connection. |
| yt-dlp / HTTP download | Fetching sources from URLs |

---

## 8. Possible later (not MVP)
- Campaign totals, earnings per campaign, and video or animated watermarks (the rest of campaigns is FR-CMP).
- CPM and earnings estimates.
- Payouts and estimate-versus-actual.
- View snapshots.
- Dashboards and analytics (hook analytics).
- Social accounts.
- LLM post metadata (captions, hashtags, titles).
- "To submit" list.
- Duplicate-post warning.
- YouTube Data API view fetching.
- Official API publishing with an approval gate.
- Usable Arabic support: a better Arabic Whisper model (e.g. `large-v3` or an Egyptian-Arabic fine-tune), Arabic-aware highlight prompts, and Arabic RTL captions (FR-RND-12).

---

## 9. Resolved decisions

| Decision | Choice | Date |
|---|---|---|
| LLM | Local `gemma4:12b` via Ollama on the host, plus manual Claude import (no paid API) | 2026-11-07 |
| GPU | RTX 3060 12 GB, Whisper `large-v3-turbo`; CUDA libs via pip, no CUDA base image (ADR 0003) | 2026-11-07 |
| WSL memory | `.wslconfig` raised to 12 GB with mirrored networking; verified | 2026-11-07 |
| Review flow | Auto-render every candidate, then review | 2026-11-07 |
| Links | Many per clip, tagged by platform, entered manually | 2026-11-07 |
| Log fields | Status, posted date, notes | 2026-11-07 |
| Permission | Required type + required note per source | 2026-11-07 |
| Login | None. Localhost only | 2026-11-07 |
| Clip defaults | 20–60 s, 15 picks, auto-crop with fit-blur fallback | 2026-11-07 |
| Fonts | Bundled, open-licensed (OFL) | 2026-11-07 |
| Tooling | git, `docs/` folder, pnpm, uv | 2026-11-07 |
| Languages | Arabic and English only; chosen per source, never auto-detected (FR-TRN-06) | 2026-11-07 |
| Language source | From the inbox `ar/` or `en/` folder (FR-SRC-10) or the form; default English; changeable later with re-transcription (FR-TRN-07) | 2026-11-07 |
| Whisper model for Arabic | Keep `large-v3-turbo` for now. The owner accepted lower Arabic accuracy to avoid the 3.1 GB `large-v3` download; revisit later | 2026-11-07 |
| Arabic captions | Arabic sources get Arabic RTL captions with an Arabic font (FR-RND-12) | 2026-11-07 |
| MVP language focus | English only. Arabic transcripts from `large-v3-turbo` were unusable on a real clip; Arabic quality, prompts and captions are deferred to §8. Already-built language plumbing stays | 2026-11-08 |
| Face detector | UltraFace RFB-320 ONNX (MIT) behind a `FaceDetector` port, instead of MediaPipe: MediaPipe needs several hundred MB of downloads on a metered connection, and onnxruntime and numpy already ship in the worker-gpu image (ADR 0008) | 2026-11-08 |
| Campaigns | Back in scope without earnings: rules (text + files), checklist, one always-visible image watermark per campaign overridable per video; failed checks block Keep until overridden with a reason; rules feed detection; changing a watermark does not re-render old clips (§4.8) | 2026-11-11 |
| Folders | Inbox with permission subfolders, move on import, output folder for kept clips; upload and URL kept | 2026-11-07 |

**Still open:** none.
