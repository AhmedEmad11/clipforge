# ADR 0002: LLM strategy

Status: accepted (2026-11-07).

## Context
Highlight detection needs an LLM (SRS §4.3). Paid API keys are not allowed (SRS §2.3): the owner only has a Claude subscription. The GPU is an RTX 3060 12 GB, shared with Whisper, so models run one after another (FR-HLT-13). The owner already has Ollama 0.40.3 installed in WSL with `gemma4:12b` downloaded (about 7.5 GB in `~/.ollama`). Internet usage is metered, so nothing should be downloaded twice.

On 2026-11-07 we found that with Docker Desktop on WSL2 (default NAT networking), `host.docker.internal` resolves to the Windows host, not to the WSL distro. Containers got "connection refused" from the Ollama server running inside WSL.

## Options considered
- **Ollama in WSL, reached through WSL mirrored networking** (`networkingMode=mirrored` in `.wslconfig`): reuses the existing install and model, with no download. Needs a WSL setting and a restart.
- **Containerized Ollama** (`ollama/ollama` image with GPU, models bind-mounted from `~/.ollama`): reachable by service name and reproducible, but the image is several GB to download. Rejected because of metered internet.
- **Ollama for Windows**: another install and download, and it splits tooling across operating systems.
- **Paid hosted API** (Claude, OpenAI): better quality, but breaks the no-paid-API constraint.

## Decision
- The default provider is local **Gemma** (`gemma4:12b`), served by the **Ollama install in WSL**. It runs as a systemd user service with `OLLAMA_HOST=0.0.0.0:11434`, `OLLAMA_MAX_LOADED_MODELS=1`, `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=2m`, flash attention and a `q8_0` KV cache.
- Containers reach it at `http://host.docker.internal:11434` (`DOCKER_OLLAMA_URL`). This relies on WSL mirrored networking. Host-side tools use `http://localhost:11434`.
- Harder cases use a manual **"Ask Claude"** flow. The owner exports a prompt bundle, asks Claude Code using the subscription, and uploads the returned JSON (FR-HLT-10/11). The app never calls Claude on its own.
- All LLM access goes through `adapters/llm/`, behind a provider interface.

## Consequences
- No Ollama image is downloaded, and the existing model is reused.
- If mirrored networking can't be used, the fallback is a Windows `netsh interface portproxy` rule (needs admin) or the containerized option above.
- The short keep-alive frees GPU memory for Whisper soon after LLM stages finish.
- Pick quality is limited by a 12B local model. The Claude import path is the escape hatch.
