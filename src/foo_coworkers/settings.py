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
    # Restricted resources that are never indexed or returned (D-05). Names are
    # fnmatch patterns: Mattermost channel names, BookStack book slugs, Redmine
    # project identifiers, Gitea "<owner>/<repo>". Admin-owned; teams can't override.
    # The draft policy's channel names (payroll, hr, security, exec-private,
    # team-exec-*) plus the channels that actually hold that data in the seed:
    # hr-cases, security-private, team-fin-payroll, team-people-employee-relations.
    deny_mattermost_channels: tuple[str, ...] = (
        "payroll",
        "hr",
        "security",
        "exec-private",
        "team-exec-*",
        "hr-cases",
        "security-private",
        "team-fin-payroll",
        "team-people-employee-relations",
    )
    deny_bookstack_books: tuple[str, ...] = ("people-ops-confidential",)
    deny_redmine_projects: tuple[str, ...] = ("security", "people")
    deny_gitea_repos: tuple[str, ...] = ()
    # Local embedding model (fastembed) and where its files are cached.
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache: Path = LOCAL / "fastembed"

    # --- WS-2 MCP settings ---

    # --- WS-3 coworkers and observability settings ---


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # required fields come from the environment
