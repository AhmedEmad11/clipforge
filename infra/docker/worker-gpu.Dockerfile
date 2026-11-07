FROM python:3.12-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && apt-get clean
COPY --from=ghcr.io/astral-sh/uv:0.13.0 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"
WORKDIR /app
COPY pyproject.toml uv.lock ./
# CUDA 12 and cuDNN 9 come from pip wheels (the `gpu` extra), not an nvidia/cuda base (ADR 0003).
RUN uv sync --frozen --no-dev --extra gpu --no-install-project
COPY . .
RUN uv sync --frozen --no-dev --extra gpu
# CTranslate2 loads libcublas/libcudnn at run time; the wheels put them under site-packages/nvidia.
ENV LD_LIBRARY_PATH="/app/.venv/lib/python3.12/site-packages/nvidia/cublas/lib:/app/.venv/lib/python3.12/site-packages/nvidia/cudnn/lib"
CMD ["rq", "worker", "gpu"]
