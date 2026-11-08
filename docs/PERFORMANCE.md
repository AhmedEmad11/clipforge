# Performance (NFR-P1, NFR-P2, NFR-P3)

Measured on the owner's machine: WSL2, RTX 3060 12 GB, Docker Desktop, Ollama in WSL with `gemma4:12b` (Q4_K_M, `num_ctx` 16384). Numbers come from real runs on 2026-11-08, not from a benchmark suite. Variance is large for anything that loads a model.

## Results

| Requirement | Limit | Measured | Verdict |
|---|---|---|---|
| NFR-P1: 60-minute source to candidates | 15 min | transcribe 197 s + detect_highlights 644 s, about 14 min (extract/analyze audio add under a minute) | Pass, with little margin |
| NFR-P2: 60-second clip render on CPU | 90 s | about 16 s (veryfast, CRF 21, face tracking on) | Pass, large margin |
| NFR-P3: review queue with 1,000 clips | 1 s | under 1 s with 2 SQL statements (test `test_nfr_p3_queue_of_1000_clips_is_fast_and_has_no_n_plus_one`); the Log uses at most 5 statements | Pass |

### Where the 14 minutes go (NFR-P1)
- Whisper `large-v3-turbo` on the GPU: about 3.3 min for 60 min of audio.
- detect_highlights, 7 windows of 600 s: about 23 s per window once the model is loaded (about 2.7 min in total) plus the **cold model load, 2 to 7 min** (it varies run to run; Ollama reads the 8 GB model from the WSL disk). The load dominates and is the main source of variance.
- Whisper and Gemma never share VRAM (FR-HLT-13), so their times add up. The stage unloads Gemma when it ends, so the next video pays the cold load again if it arrives more than the keep-alive after the last call.

### Known variance
- A cold Gemma load of 7 min puts a 60-minute source at the 15 min limit; a 2 min load gives about 9 min. Each extra hour of source adds about 3.3 min of Whisper and 2.7 min of LLM time, so a source much longer than 60 minutes will exceed the limit on this hardware.
- Changing `num_ctx` or the model between calls forces a reload (about 145 s). The code keeps both constant on purpose.
- Windows Defender, an idle Docker VM or a nearly full disk (see the Docker data disk note in `docs/WORKFLOW.md`) slow model loads and ffmpeg.

## Changes considered in the Phase 6 pass
- **Pre-load Gemma while Whisper runs: rejected.** Whisper (about 3 GB) plus Gemma at 16k context (about 9 to 10 GB with the q8 KV cache) does not fit in 12 GB with headroom, and an out-of-memory failure in Whisper costs more than the 2 to 7 minutes saved. FR-HLT-13 also forbids overlap.
- **Warm-up call at the start of detect_highlights: no gain.** The first real request already pays the load; a separate warm-up only adds a call.
- **Warm-up in analyze_audio (CPU, runs between Whisper and detection): not done.** That stage lasts seconds, so it would hide almost nothing, and it would add a hidden dependency on Ollama to a CPU stage.
- **Redundant work removed or avoided:** settings are read once per job (one query) and not per call; read-only list endpoints skip the settings query; `ensure_audio` re-extracts audio only when it is missing, so cleanup does not cost anything on a normal run; the review queue stays at two statements.
- **Not changed, by design:** window size 600 s and overlap 60 s (about 10 percent extra LLM work for boundary safety, ADR 0007); render preset `veryfast` (already 5 times faster than the limit; use `CLIPFORGE_RENDER_PRESET` to trade speed for size).
- Ideas for later if P1 becomes a problem: raise `OLLAMA_KEEP_ALIVE` while a batch of videos is queued (keeps the model loaded between videos, but holds VRAM that Whisper needs, so it only works if Whisper runs first for all videos), a smaller or faster-loading model for detection (quality trade-off for the owner to judge), and skipping windows with little speech.

## How to re-measure
1. Stage times for a source (any stage, from the database):
   ```bash
   docker compose -f infra/docker-compose.yml exec -T postgres sh -c \
     'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "select s.original_filename, r.stage, round(extract(epoch from r.finished_at - r.started_at)) as seconds from stage_runs r join sources s on s.id = r.source_id order by s.created_at desc, r.started_at"'
   ```
   NFR-P1 is the sum of `transcribe`, `analyze_audio` and `detect_highlights` (plus `extract_audio`) for a 60-minute source. The `detect_highlights` output on the source page shows `llm_seconds`; the difference to the stage time is the model load.
2. Render time: `clip_versions.render_seconds` for a 60 s clip (`select version, duration_s, render_seconds from clip_versions order by created_at desc limit 10`). Render on an otherwise idle machine; two renders in parallel slow each other down.
3. Queue speed: `cd backend && uv run pytest -m integration -k nfr_p3` (needs Postgres and Redis from `make up`).
4. For a cold-load measurement, run `ollama stop gemma4:12b` (or wait for the keep-alive to expire) before starting detection, and note the time of the first window.
