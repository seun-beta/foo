"""Configuration from the environment, `.env` and `.local/settings.env` (gitignored).

Every variable is prefixed ``FOO_`` except ``OPENAI_API_KEY``. Workstreams add their
own fields in their marked section below.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / ".local"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FOO_",
        env_file=(ROOT / ".env", LOCAL / "settings.env"),
        extra="ignore",
    )

    # Our own database (D-29)
    db_url: str = "postgresql://foo:foopass@localhost:5433/foo"

    # Mattermost
    mm_url: str = "http://localhost:8065"
    mm_admin_user: str = "admin"
    mm_admin_password: str

    # Gitea (admin basic auth + Sudo header, D-17)
    gitea_url: str = "http://localhost:3000"
    gitea_admin_user: str = "foo-admin"
    gitea_admin_password: str

    # BookStack (admin API token)
    bookstack_url: str = "http://localhost:6875"
    bookstack_token_id: str
    bookstack_token_secret: str

    # Redmine (admin API key + X-Redmine-Switch-User, D-17)
    redmine_url: str = "http://localhost:3080"
    redmine_admin_api_key: str

    # Shared secret the Agents plugin sends to our MCP servers (D-17)
    mcp_shared_secret: str

    # LLM
    openai_api_key: str = Field(validation_alias="OPENAI_API_KEY")

    # --- WS-1 knowledge settings ---
    # Local embedding model (fastembed) and where its files are cached.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache: Path = LOCAL / "fastembed"

    # --- WS-2 MCP settings ---
    mcp_bind_host: str = "127.0.0.1"  # our MCP servers listen here
    mcp_public_host: str = "host.docker.internal"  # how Mattermost (in Docker) reaches them
    mcp_knowledge_port: int = 8790
    mcp_redmine_port: int = 8791

    # --- WS-3 coworkers and observability settings ---
    # Self-hosted Langfuse (D-23, docker-compose.langfuse.yml); keys in .local/settings.env
    langfuse_url: str = "http://localhost:3001"
    langfuse_public_key: str
    langfuse_secret_key: str
    # Password of the seeded employees, for live evals that chat as lee.kowalski etc.
    mm_user_password: str


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required fields come from the environment
