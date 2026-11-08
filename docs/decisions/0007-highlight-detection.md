# 0007. Highlight detection

Status: accepted (2026-11-08)

## Context
Phase 3 (FR-HLT-01..13) turns a transcript into 15 scored, non-overlapping clip candidates. The default proposer is local `gemma4:12b` (Q4_K_M) on an RTX 3060 12 GB, shared with Whisper (FR-HLT-13). The owner can also paste a second opinion from a Claude subscription (Ask Claude). Measured on this host: a 10-minute window (~3.8k prompt tokens) takes ~23 s and ~480 output tokens at `num_ctx` 16384; the cold model load takes ~125 s; changing `num_ctx` between calls forces a ~145 s reload; with Gemma 4's thinking mode on, one window takes ~270 s.

## Options considered
- Window size: the whole transcript in one call (needs a much larger context, slow and less accurate on long videos) vs. fixed-time windows that overlap. Chosen: 600 s windows with 60 s overlap, aligned to segment boundaries, so a passage that straddles a boundary is fully visible in one window.
- How the LLM points at text: timestamps vs. word indices. Word indices are exact, contiguous per source (ADR 0006) and cannot land mid-word. Each transcript line is `[first_word-last_word] mm:ss text`.
- Structured output: ask for JSON in the prompt and parse vs. Ollama's `format` = JSON schema. Chosen: send the schema as `format` and still validate every reply with Pydantic (FR-HLT-08).
- Where signals live: a DB table/column vs. a small file. A per-second loudness series is derived data, only read in bulk, and rebuilt by one stage.
- Stage chain: run audio analysis before transcribe vs. after. Chosen order below.

## Decision
- **Chain:** `... extract_audio -> transcribe (gpu) -> analyze_audio (default/CPU) -> detect_highlights (gpu)`. The source becomes `ready` when `detect_highlights` finishes. `detect_highlights` runs on the `gpu` queue with its single worker, so it never overlaps Whisper (FR-HLT-13). It asks Ollama to unload all models when it ends (also on failure) so Whisper has the VRAM for the next job.
- **LLM call:** `POST /api/generate` with `stream: false`, `think: false` (mandatory: see Context), `format` = the candidates JSON schema, `options` = `num_ctx` (16384) and `temperature` (0.2), `keep_alive` from settings. Options are identical on every call. The HTTP timeout is 600 s because a cold load alone takes ~2 minutes. The adapter returns raw text, the model name and timings; validation and retries live in the stage.
- **Contract:** one Pydantic model (`CandidateBatch`) is the source of truth. Its JSON schema is committed as `app/prompts/highlights/candidates.schema.json` (a test fails if they drift) and is used for Ollama's `format` and embedded in the Claude bundle. Prompts are versioned text files (`v1.txt` -> `highlights-v1`, `claude_bundle_v1.md` -> `claude-bundle-v1`) with `{{placeholder}}` substitution.
- **Retries (FR-HLT-08):** invalid JSON or schema errors are retried up to `llm_max_retries` (2) times per window, with the validation errors appended to the prompt. After that the stage fails, not retryable (three tries already failed), with a message that names the window. Connection errors fail the stage as retryable (runner backoff); an unknown model is not retryable.
- **Snapping (FR-HLT-02/03, `core/highlights.py`):** reversed indices are swapped; indices partly outside the transcript are clamped, fully outside are dropped. A proposal outside its own window is dropped (hallucinated index). Start = start of the segment holding `start_word`; end = end of the segment holding `end_word`. Shorter than min (20 s): add following segments, then preceding ones, never passing max. Longer than max (60 s): remove trailing segments while the end is past max; if that leaves less than min, cut at the last word that ends within max. A span always starts at a word start and ends at a word end. A proposal that cannot fit is stored as dropped with a reason.
- **Features (FR-HLT-04):** loudness = percentile (0..1), within the source's per-second RMS series, of the span's 75th-percentile second. (The first version used the span's loudest second; on a real 18-minute video every candidate scored 0.77–1.0, because any 20–60 s span contains one loud second, so it could not separate candidates.) Speech rate = words/s of the span divided by the median words/s over segments, divided by 2 and capped at 1 (the median scores 0.5). Missing signals score 0.5.
- **Score:** `llm = mean(hook_strength, self_contained, payoff, surprise) / 10`; `base = 100 * (w_llm*llm + w_loud*loud + w_rate*rate)` with weights normalized to sum 1 (defaults 0.7/0.15/0.15); `score = clamp(base + agreement_bonus, 0, 100)`. `base_score` is stored, and every merge restarts from it, so re-merging is stable.
- **Merge (FR-HLT-05/06/12):** by base score descending (ties: start, end, origin, id), a candidate whose overlap with a kept one exceeds the threshold (intersection / shorter duration, default 0.5) is dropped with a reason. When the two come from different origins the kept one gets the bonus (default +10) once. Kept candidates are ranked by final score and cut to the top N (15). Dropped and rejected proposals stay in the table for debugging; `eligible=false` marks proposals rejected while snapping, which merge never touches.
- **Signals:** `signals.json` next to `original.mp4` (`{version, interval_s: 1.0, loudness_rms_db: [...]}`), written atomically by `analyze_audio` with ffmpeg `asetnsamples=n=16000:p=0,astats=metadata=1:reset=1,ametadata=print` (one RMS value per second, parsed by a pure function). It is removed with the source directory.
- **Ask Claude:** the bundle is a Markdown download with the full line-format transcript, Gemma's kept picks, the rules and the exact schema. The import takes the file's text in a JSON body (`{"content": "..."}`), because `python-multipart` is not installed and no new dependency was added. It accepts a reply wrapped in a code fence. A re-import replaces the previous `claude_import` rows. The app never calls Claude. Re-rendering after a re-merge is Phase 4 and left as the no-op `on_candidates_changed`.

## Consequences
- A 60-minute video needs about 7 windows, ~3 minutes of LLM time once the model is warm, plus ~2 minutes for the first load.
- Re-running `transcribe` changes word indices, so `claude_import` candidates created against the old transcript become stale; re-import them. The Gemma candidates are rebuilt automatically because the chain re-runs.
- Candidate timings are proposals until rendering (Phase 4) confirms them against the video.
- Arabic transcripts run through the same English prompt; Arabic-aware prompts remain deferred (SRS §8).

## Measurements on the owner's machine (2026-11-08)
- A real 18.5-minute English video: 2 windows, 10 valid candidates on the first try, 487 s in `detect_highlights`. Each window took 25–44 s; the rest was loading Gemma.
- A cold Gemma load inside WSL takes 2–7 minutes and varies from run to run. The time goes into copying the weights to the GPU through WSL's GPU paravirtualization, on one busy kernel thread. The disk reads at 351 MB/s, so the disk is not the cause. `use_mmap: false` (328 s) and `GGML_CUDA_NO_PINNED=1` (407 s) did not help.
- Keeping Gemma resident while Whisper runs was tested. VRAM peaked at 11.8/12.3 GB and Whisper slowed from 197 s to 373 s on a 60-minute source, so the unload-before-Whisper design stays.
- Estimated NFR-P1 total for a 60-minute source: about 3.3 min of Whisper, 2–7 min of Gemma load and about 3 min of windows, or 9–13 minutes of the 15-minute budget.

## Update 2026-11-08: sentence snapping and subject headlines (owner feedback)
- The owner saw clips that ended mid-sentence. Whisper segments often stop at a comma, so snapping to segment ends was not enough. `TranscriptIndex` now builds **sentence units** from word punctuation (. ? ! …). It falls back to segments only when a transcript has no sentence punctuation at all.
- `snap_span` takes `overrun_s` (setting `clip_overrun_s`, default 10 s). A clip may end up to that far past `clip_max_s` so the last sentence finishes. If the sentence is still running beyond that, the clip ends at the previous sentence end. Only a single sentence longer than the whole limit is cut, preferring a clause end (, ; :). Length warnings on renders allow the overrun.
- The on-screen headline is now the candidate's **title**, which prompt v2 asks for as the clip's subject in 3–8 words, instead of the opening line. `hook` stays as the opening line for review context. Prompts moved to `highlights-v2`, `claude-bundle-v2` and `hooks-v2`; the v1 files are kept for history.

