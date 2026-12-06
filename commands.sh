# Run the company's systems in Docker and our app, Celery and Flower on the host.
# Every terminal that runs our Python code needs the export below first.

# --- Terminal 1: Docker services (Langfuse, the four systems, Postgres, Redis) ---
docker compose -f docker-compose.langfuse.yml up -d --wait
docker compose -p takehome up -d --wait postgres mattermost gitea wiki redmine redis

# --- Every terminal below: Mattermost, the plugin and the webhooks call the app here ---
export FOO_APP__PUBLIC_HOST=host.docker.internal

# --- Terminal 2: the FastAPI app (MCP servers, webhooks, listeners, /coworker) ---
uv run uvicorn foo_coworkers.app:app --port 8790 --reload

# --- Terminal 1, once the app is up: register the MCP servers and webhooks ---
uv run python -m foo_coworkers.setup mcp webhooks

# --- Terminal 1: prompts, tables, Mattermost allow-list and plugin, coworkers, /coworker ---
uv run python -m foo_coworkers.setup prompts db plugin coworkers command

# --- Terminal 3: Celery worker with beat (sync tasks, scheduled crawls) ---
mkdir -p .local/beat
uv run celery -A foo_coworkers.tasks worker --beat --concurrency 2 --loglevel info --schedule .local/beat/schedule

# --- Terminal 4: Flower, the Celery dashboard at http://127.0.0.1:5555 ---
uv run celery -A foo_coworkers.celery_app:celery_app flower --port=5555 \
  --basic-auth="$(grep ^FLOWER_BASIC_AUTH= .env | cut -d= -f2-)"
