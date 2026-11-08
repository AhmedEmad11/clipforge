# 0006. Transcription engine settings and storage

Status: accepted (2026-11-07)

## Context
Phase 2 (FR-TRN-01..06) runs faster-whisper on the 12 GB GPU that Gemma also uses (FR-HLT-13). The internet connection is metered and the host has no ffmpeg or CUDA libraries.

## Options considered
- Where faster-whisper lives: base dependencies vs. an optional `gpu` extra installed only in the worker-gpu image. The extra keeps the API image, CPU worker and host tests small.
- Whisper context: `condition_on_previous_text=True` (default) vs. `False`. Feeding earlier text back in makes Whisper repeat itself on long, quiet audio; sources are up to hours long.
- Stage layout: one stage vs. `extract_audio` (CPU queue) then `transcribe` (gpu queue). Splitting keeps ffmpeg off the GPU queue and makes each stage retryable.
- Words: UUID vs. bigint ids. A 60-minute source has about 10k words, so words use a bigint identity and a denormalized `source_id` with a unique `(source_id, idx)` index. `idx` is global per source and contiguous because Phase 3 prompts reference words by it.

## Decision
- `faster-whisper`, `nvidia-cublas-cu12` (12.4-12.5) and `nvidia-cudnn-cu12` (9.1-9.5) are in `[project.optional-dependencies] gpu`. Older cuBLAS/cuDNN builds are pinned on purpose: they are about 0.5 GB smaller than the latest and work with CTranslate2 4.x. `faster_whisper` is imported lazily inside the adapter.
- `condition_on_previous_text=False`, VAD on, beam size 5. The language is not detected: it is the per-source language chosen by the owner (`ar` or `en`, setting `default_language`, FR-TRN-06) and is passed to Whisper. Whisper's reported language and probability are stored in `StageRun.output_ref` for debugging only; they never overwrite `Source.language`.
- Device `auto` = CUDA if `ctranslate2.get_cuda_device_count() > 0`, else CPU with `small`. The model and device that ran are stored in `StageRun.output_ref` and `Source.transcript_model`.
- The engine is created per job. RQ forks a work-horse per job, so VRAM is released when the job ends.
- Before loading on CUDA the stage asks Ollama to unload its models (best effort, never fails the stage).
- The adapter reads the `extract_audio` WAV (16 kHz mono s16le) with the stdlib `wave` module and passes a float32 array to Whisper, so faster-whisper never decodes through PyAV. faster-whisper 1.2.1 calls `av.open(..., metadata_errors=...)`, which PyAV 16+ removed (the lock has 19.0.2); this was found on the first real GPU run on 2026-11-07.
- Models cache in `{models_dir}/whisper` (`~/ClipForge/models` on the host, inside the single `/data` bind mount).
- There is no English-only check. `large-v3-turbo` is kept for Arabic even though `large-v3` is more accurate for it; the owner accepted lower Arabic accuracy to avoid the 3.1 GB download and will revisit it (SRS §9). Auto-detect was dropped because it said `en` (0.85) for an Arabic gameplay clip and Whisper then produced English text.

## Consequences
- Transcription needs the worker-gpu service running (it is part of `make up`). Without a GPU the same service runs on CPU.
- Re-running a transcript replaces it in one transaction; later phases that hang data off word ids must use `(source_id, idx)`, not row ids.
- 2026-11-08: a punctuated, topic-neutral style hint is passed as `hotwords` (setting `whisper_style_hint`; empty disables it). With `condition_on_previous_text` off, Whisper otherwise drops most punctuation and capitals, and clip ends rely on sentence punctuation (ADR 0007 update). On the owner's audio, full stops went from 21 to 55 per 6 minutes, with no loops.
