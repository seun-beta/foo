# Our code (D-68): one image for the app (uvicorn) and the Celery worker. Secrets come from
# the environment (Compose env_file), never from the image.
FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.6.4 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never PATH=/app/.venv/bin:$PATH
WORKDIR /app

# Dependencies first, so a code change doesn't reinstall them.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# The code and what it reads at run time; settings.py finds them relative to /app.
COPY src ./src
COPY scripts ./scripts
COPY prompts ./prompts
COPY templates ./templates
COPY settings.yaml ./
RUN uv sync --frozen --no-dev

# .local holds the embedding model cache (a bind mount) and Celery beat's schedule (a volume).
RUN useradd --uid 1000 --create-home foo && mkdir -p .local/fastembed .local/beat && chown -R foo .local
USER foo
