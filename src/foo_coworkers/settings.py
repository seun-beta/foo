"""Every setting, in one place (D-54).

This module only declares the settings and their types. The values live in
``settings.yaml`` at the repo root (committed, no secrets); the secrets come from
``.env`` (gitignored, every secret of the project in one file, D-70). Environment
variables override both: ``FOO_<NAME>`` for a top-level setting, ``FOO_<SECTION>__<NAME>`` inside a
section (``FOO_KNOWLEDGE__RRF_K=70``), and ``OPENAI_API_KEY``. A setting missing from
every source stops the program at start-up.

Code reads ``get_settings()`` at its entry points and passes the section it needs down
(``settings.knowledge``, ``settings.ownership``, ...), so the functions below stay
plain functions of their arguments.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

from foo_coworkers.contracts import EvidenceKind, Source
from foo_coworkers.denylist import Denylist

ROOT = Path(__file__).resolve().parents[2]

RepoPath = Annotated[Path, AfterValidator(lambda path: ROOT / path)]
"""A path in settings.yaml, relative to the repo root."""


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt key in settings.yaml is an error


class KnowledgeSettings(Section):
    """The knowledge layer (WS-1): crawling, the index, ranking (D-31) and conflicts."""

    embedding_model: str
    embedding_cache: RepoPath
    chunk_chars: int
    client_timeout: float
    bookstack_email_domain: str
    chat_title_chars: int
    cli_sources: frozenset[Source]
    search_results: int
    conflict_search_results: int
    rrf_k: int
    candidates: int
    authority: dict[Source, float]
    stale: float
    disputed: float
    freshness_drop: float
    freshness_days: int
    activity: float
    max_live_checks: int
    max_disputes_shown: int
    snippet_chars: int
    max_similar: int
    similar_title: float
    similar_anywhere: frozenset[Source]
    stale_after_days: int


class OwnershipSettings(Section):
    """The ownership graph (D-13, D-33)."""

    weights: dict[EvidenceKind, float]
    half_life_days: int
    max_person_claims: int
    stale_factor: float
    disputed_factor: float
    confidence_digits: int
    chat_detail_chars: int
    ask_when_unclear: str


class AppSettings(Section):
    """The FastAPI app that serves everything (D-63), a Compose service (D-68)."""

    port: int
    public_host: str

    @property
    def public_url(self) -> str:
        """How Mattermost and the source systems reach the app on the Compose network."""
        return f"http://{self.public_host}:{self.port}"


class McpSettings(Section):
    """Our MCP servers (WS-2) and their registration in the Agents plugin."""

    directory_timeout: float
    redmine_timeout: float
    redmine_error_chars: int
    register_timeout: float


class CoworkersSettings(Section):
    """Coworker templates, provisioning and the scheduler (WS-3)."""

    templates_dir: RepoPath
    poll_seconds: int
    mattermost_timeout: float
    error_chars: int


class FormSettings(Section):
    """The ``/coworker`` slash command and its form (D-71). ``command_token`` is the token
    Mattermost made for the command (``scripts/register_command.py`` writes it to ``.env``)."""

    trigger: str
    team: str
    name_max_chars: int
    display_name_max_chars: int
    # secret
    command_token: str


class TracingSettings(Section):
    """What our code sends to Langfuse (D-23, D-41, D-73)."""

    enabled: bool  # off: spans are no-ops and nothing is sent
    environment: str  # Langfuse's environment filter: keeps test and demo traces apart
    fastmcp_mode: Literal["native", "propagation_only", "off"]  # fastmcp.settings.telemetry_mode
    fastapi_spans: bool  # FastAPI's native OpenTelemetry request spans
    redacted: str  # replaces a credential in anything traced


class PromptsSettings(Section):
    """The LLM prompts kept in Langfuse prompt management (D-75)."""

    label: str  # the version our code reads: the one with this label
    cache_seconds: int  # the SDK refetches a prompt this long after the last fetch


class EvalsSettings(Section):
    """The eval runner (Langfuse experiments, D-74) and the demo."""

    chat_poll_seconds: int
    chat_timeout_seconds: int
    demo_team: str
    test_channel: str
    sync_poll_seconds: float
    sync_timeout_seconds: int
    detail_chars: int
    top_urls_shown: int
    score_comment_chars: int


class SyncSettings(Section):
    """Event-driven sync (D-08, D-09, D-57, D-64): webhook routes, Celery tasks and beat, the
    Mattermost listener. The secrets come from ``.env`` (``FOO_SYNC__<NAME>``)."""

    hook_name: str
    max_body_bytes: int
    max_attempts: int
    retry_base_seconds: int
    retry_max_seconds: int
    mm_catchup_seconds: int
    mm_reconnect_seconds: float
    mm_overlap_seconds: int
    crawl_incremental_hours: int
    crawl_full_days: int
    register_timeout: float
    bookstack_admin_email: str
    redmine_admin_user: str
    bookstack_hook_timeout: int
    # secrets
    gitea_secret: str
    redmine_secret: str
    bookstack_secret: str
    bookstack_admin_password: str
    redmine_admin_password: str


class CallLimits(Section):
    """Tool calls allowed in one clock minute and in one UTC day."""

    minute: int
    day: int


class SecuritySettings(Section):
    """Rate limits, content screening and the citation check (WS-7, D-25, D-59 to D-62)."""

    user_limits: CallLimits
    coworker_limits: CallLimits
    classifier_url: str
    classifier_model: str
    classifier_reasoning_effort: str
    classifier_timeout: float
    classifier_workers: int
    citation_window_minutes: int
    listener_retry_seconds: float
    scan_sample: int
    scan_report_chars: int
    secret_files: list[RepoPath]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FOO_",
        env_nested_delimiter="__",
        env_file=ROOT / ".env",
        yaml_file=ROOT / "settings.yaml",
        extra="ignore",
    )

    # Our own database (D-29) and Celery's broker (D-64)
    db_url: str
    redis_url: str

    # Each system has two base URLs (D-68): ``*_url`` is what people open, used to build every
    # link we store and cite; ``*_api_url`` is where our code calls it (the Compose service
    # name inside the containers, the same as ``*_url`` on the host).

    # Mattermost
    mm_url: str
    mm_api_url: str
    mm_admin_user: str
    mm_admin_password: str
    mm_user_password: str  # the seeded employees', for live evals and the demo

    # Gitea (admin basic auth + Sudo header, D-17)
    gitea_url: str
    gitea_api_url: str
    gitea_admin_user: str
    gitea_admin_password: str

    # BookStack (admin API token)
    bookstack_url: str
    bookstack_api_url: str
    bookstack_token_id: str
    bookstack_token_secret: str

    # Redmine (admin API key + X-Redmine-Switch-User, D-17)
    redmine_url: str
    redmine_api_url: str
    redmine_admin_api_key: str

    # Shared secret the Agents plugin sends to our MCP servers (D-17)
    mcp_shared_secret: str

    # LLM
    openai_api_key: str = Field(validation_alias="OPENAI_API_KEY")

    # Self-hosted Langfuse (D-23, docker-compose.langfuse.yml)
    langfuse_url: str
    langfuse_public_key: str
    langfuse_secret_key: str

    app: AppSettings
    knowledge: KnowledgeSettings
    ownership: OwnershipSettings
    mcp: McpSettings
    coworkers: CoworkersSettings
    form: FormSettings
    evals: EvalsSettings
    tracing: TracingSettings
    prompts: PromptsSettings
    sync: SyncSettings
    security: SecuritySettings
    denylist: Denylist  # restricted resources (D-05), see denylist.py

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Highest priority first: arguments, environment, the secrets files, settings.yaml."""
        return (init_settings, env_settings, dotenv_settings, YamlConfigSettingsSource(settings_cls))


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # values come from settings.yaml and the environment
