# 0011. Campaigns: watermark overlay, rule checks and rules files

Status: accepted (2026-11-11)

## Context
Phase 7 (FR-CMP-01..12) lets the owner clip videos under a campaign brief: rules text and files, an editable checklist, one watermark that must be on every frame, a check of every rendered clip against the checklist, and a Keep that is blocked while a check fails. Constraints: no new dependency (metered connection; a new package invalidates the Docker dependency layers, including the ~1.1 GB GPU extra), the LLM only through `adapters/llm/` and always mocked in tests, argument-list ffmpeg only, and the campaign link is never fetched.

## Options considered

**Watermark**
1. Burn it into the source video once. Rejected: changes the original, and a re-cut or a per-video override would need a second copy.
2. A second `-i` image input and an `overlay` filter after the `ass` filter in the existing render graph. Chosen.
3. Extra pass over the finished MP4. Rejected: a second encode loses quality and time.

**Rule checks**
1. Check when Keep is pressed only. Rejected: the owner would see problems late and the Log could not show results.
2. Check after each render, store the result on the version, and re-check on Keep. Chosen.
3. A rules engine with expressions per campaign. Rejected: campaign rules have no fixed format (FR-CMP-03); six fixed rule kinds cover what the owner asked for and the free-form rest is a manual tick.

**Rules files**
1. Extract PDF text with a library (for example pypdf). Rejected: a new dependency (see Context).
2. Extract text from TXT and MD only; keep PDFs and images for reference; the owner pastes important PDF text into the rules field. Chosen (FR-CMP-02).

## Decision
- **Data.** Migration 0010: `campaigns` (name unique on `lower(name)`, link, deadline, status, notes, rules_text, `checklist` JSONB, watermark path/filename/position/width_pct/opacity/margin_px), `campaign_files` (filename, content_type, size, path, extracted_text), `sources.campaign_id` (nullable, `ON DELETE RESTRICT`), `sources.watermark_mode` (`campaign`/`custom`/`none`, default `campaign`) with custom watermark path/filename/settings, and on `clip_versions`: `watermark`, `rule_results`, `manual_checks` (JSONB) and `rules_override_reason`.
- **Storage.** `<media>/campaigns/<id>/files/<file id><ext>` and `<media>/campaigns/<id>/watermark.<ext>`; a video's own watermark is `<media>/sources/<id>/watermark.<ext>`. `scripts/backup.sh` archives the whole `media/` folder, so campaigns are covered; `--exclude-renders` only skips `sources/*/clips` and audio. Files are stored under generated names, and the display name stays in the database. Uploads are raw request bodies with the file name in the query string (`filename=`), so FastAPI's multipart dependency is not needed; sizes are enforced while streaming (20 MB files, 5 MB watermark) and the first bytes must match the extension.
- **Watermark overlay.** `core/watermark.py` builds `[1:v]format=rgba,scale=<width_pct of 1080, even>:-2,colorchannelmixer=aa=<opacity>[wm];[cap][wm]overlay=x=..:y=..:format=auto:eof_action=repeat[v]`. The still image repeats for the whole clip, so it is on every frame. `adapters/video/render.py` adds the image as input 1 and places the overlay after `ass`, so it covers captions and headline. `pipeline/watermark.py` resolves the effective watermark when a render starts (source `none`, source `custom`, else the campaign's) and the version stores a snapshot (`path`, `filename`, `origin`, `position`, `width_pct`, `opacity`, `margin_px`). A missing image file fails the render with a next step; "custom" without an image renders without a watermark and adds a version warning. Changing a watermark never re-renders; the next re-cut uses the current one (FR-CMP-07).
- **Rule check model.** `core/campaign_rules.py` is pure. The checklist is `{min_s, max_s, watermark_required, captions_required, banned_phrases[], manual_checks[{id,label}]}`, all optional. `evaluate` returns `{rule, label, ok, reason}` for each configured rule: `length` (0.15 s tolerance for encoder rounding), `watermark` (the version has a snapshot), `captions` (the version has caption words after the owner's text edits; captions are always burned in), `banned_phrases` (case-insensitive whole word or phrase, with `\w` lookarounds so it also works for Arabic, matched against the spoken words in the clip range, the caption text including overrides, and the headline) and `manual:<id>` (ticked on the version). `pipeline/campaign_checks.py` loads the data, runs it after every successful render and stores `{passed, evaluated_at, results}` on the version. A re-cut makes a new version with no ticks and no override, so its checks run fresh.
- **Keep.** All keep paths are `PATCH /api/clips/{id}` with `status: "kept"`; `ReviewService.patch` calls `CampaignCheckService.guard_keep`, which re-evaluates the current version (so edits to the checklist apply) and answers `409 {detail, code: "campaign_rules_failed", failed_rules[], can_override: true}`. Sending `override_reason` (non-blank, 500 characters at most) keeps the clip and stores the reason on the version. A campaign with an empty checklist never blocks. A version that has not finished rendering is treated as unchecked and blocks until the render finishes or an override is given. Posting a link (`posted`) is not a Keep and is not guarded.
- **Checklist draft.** `POST /api/campaigns/{id}/checklist-draft` queues an RQ job on the `gpu` queue (it shares the GPU with Whisper, detection and hooks). The prompt is `prompts/campaign_checklist/v1.txt` (`campaign-checklist-v1`), the reply is validated against `checklist.schema.json` (generated from the Pydantic model and kept in sync by a test), with the usual retry (FR-HLT-08). The draft is returned in the RQ job result (kept for 24 h) and read with `GET .../checklist-draft/{job_id}`; the server never saves it. No table is needed because nothing about a draft must outlive its review.
- **Detection.** Videos with a campaign use `highlights-v3` and `claude-bundle-v3` (v2 plus a campaign rules block; `CLIPFORGE_CAMPAIGN_RULES_MAX_CHARS`, default 6000, about 1,500 tokens, written rules first, then each TXT/MD file). The checklist's min/max replace `clip_min_s`/`clip_max_s`; a campaign maximum sets the sentence overrun to 0, so no snapped clip is longer than the maximum. Videos without a campaign keep v2 and give the same output as before; the prompt version stored on each candidate says which was used.
- **Inbox.** `core/inbox.classify` returns `campaign_name` for `campaign/<name>/...`; the import finds the campaign case-insensitively or creates it (active, empty rules) in the same transaction as the source.

## Consequences
- Rule checks cover what is machine-checkable; everything else is the owner's tick. A banned phrase that Whisper misheard is not detected.
- The check reads the owner's final caption text, so editing a caption to remove a banned word and re-cutting fixes the clip.
- Because the checks re-run on Keep, a stale `rule_results` never lets a failing clip through after the checklist changed.
- PDFs are stored but not read; the owner must paste their text into the rules field for the model to see it.
- A draft that was not collected within 24 hours is gone; the owner asks again.
- `ON DELETE RESTRICT` plus the service check mean a campaign with videos can only be set to `ended`.

**Update 2026-11-11: trim transparent padding.** Watermark exports often have transparent borders (a 1920x1080 canvas with a small logo in a corner), and scaling the whole canvas to 20% of the frame made the logo invisible. At render time `pipeline/watermark.py` reads the image's alpha through `adapters/video/render.py` (`format=rgba,alphaextract` to raw gray bytes, size from ffprobe), and `core/watermark.alpha_bbox` returns the box of pixels with alpha > 8 using bytes operations. The overlay chain becomes `[1:v]format=rgba,crop=w:h:x:y,scale=...` and the version snapshot records `trim: [x, y, w, h]` (absent when there is no padding). A fully transparent image renders without a watermark and adds a version warning. ffmpeg `cropdetect` was rejected because it gave a wrong box on the alpha plane. The UI preview trims the same way with a canvas and `alphaBBox` in `lib/campaigns.ts`; if the browser cannot read the pixels it shows the whole image.
