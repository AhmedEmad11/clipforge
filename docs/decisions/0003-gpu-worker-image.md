# ADR 0003: GPU worker image and default Whisper model

Status: accepted (2026-11-07)

## Context
Phase 2 needs faster-whisper (CTranslate2) on the RTX 3060 12 GB. The owner's internet connection is metered, so download size matters. The CPU worker image (`python:3.12-slim` + ffmpeg) is already built and cached locally. Whisper and Gemma share the 12 GB of VRAM and run sequentially (FR-HLT-13).

## Options considered
- **`nvidia/cuda:12.6.3-cudnn-runtime-ubuntu24.04` base**: the conventional choice. ~2.1 GB compressed, plus a separate Ubuntu ffmpeg layer and a uv-managed Python. Nothing of it is cached locally.
- **`python:3.12-slim` + CUDA libraries from pip** (`nvidia-cublas-cu12`, `nvidia-cudnn-cu12`): ~1.0 GB of wheels, reuses the cached base and ffmpeg layers, same interpreter as the other images. CTranslate2 finds the libraries through `LD_LIBRARY_PATH`. The nvidia container runtime still provides the driver.
- Whisper model **`large-v3`** (~3.1 GB) vs **`large-v3-turbo`** (~1.6 GB): turbo is several times faster and uses less VRAM, with near-identical English accuracy; `large-v3` is better for non-English audio.

## Decision
Build `worker-gpu` from the same `python:3.12-slim` + ffmpeg base as `worker`, with the CUDA 12 / cuDNN 9 runtime libraries installed from pip. Default Whisper model is `large-v3-turbo`; `large-v3` remains selectable in settings. Model files live in a host-mounted cache so they are downloaded once and shared between containers and host test runs.

## Consequences
- Phase 2 download drops from ~5.4 GB to ~2.7 GB.
- The CUDA wheel versions must match what the pinned CTranslate2 expects; pin them in `pyproject.toml` (GPU extra).
- `LD_LIBRARY_PATH` must point at the wheel `lib` directories inside the image.
- English is required (FR-TRN-06), so turbo's weaker non-English accuracy is acceptable.
