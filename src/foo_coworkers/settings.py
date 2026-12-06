"""Every setting, with its value. Secrets come from ``.env``. Environment variables
override any value: ``FOO_<NAME>``, or ``FOO_<SECTION>__<NAME>`` inside a section."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from foo_coworkers.contracts import EvidenceKind, Source
from foo_coworkers.denylist import Denylist

ROOT = Path(__file__).resolve().parents[2]
ALL_SOURCES: frozenset[Source] = frozenset({"bookstack", "redmine", "gitea", "mattermost"})


class Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class KnowledgeSettings(Section):
    embedding_model: str = "BAAI/bge-small-en-v1.5"  # local fastembed model, 384 dimensions
    embedding_cache: Path = ROOT / ".local/fastembed"
    chunk_chars: int = 1000  # a chunk is about this long, and starts with the document title
    client_timeout: float = 30
    bookstack_email_domain: str = "@foo.example"  # BookStack users map to usernames by email
    chat_title_chars: int = 80  # a chat thread's title is its first line, cut to this length
    cli_sources: frozenset[Source] = ALL_SOURCES
    # Ranking: score = rrf * authority * freshness * activity * trust
    search_results: int = 8
    conflict_search_results: int = 10
    rrf_k: int = 60
    candidates: int = 50  # chunks taken from each of the full-text and vector rankings
    authority: dict[Source, float] = {"bookstack": 1.0, "gitea": 1.0, "redmine": 0.98, "mattermost": 0.96}
    stale: float = 0.9  # trust factor of a stale item
    disputed: float = 0.95  # trust factor of an item that chat disputes
    freshness_drop: float = 0.05  # an item freshness_days old loses this share of its score
    freshness_days: int = 1460
    activity: float = 0.02  # score boost per log(1 + chat links to the item)
    max_live_checks: int = 30  # live source checks per search
    max_disputes_shown: int = 5
    snippet_chars: int = 400
    max_similar: int = 2  # near-duplicates kept in one result list
    similar_title: float = 0.7  # title word overlap (Jaccard) that makes two titles "mostly the same"
    similar_anywhere: frozenset[Source] = frozenset({"mattermost"})  # else only in the same container
    stale_after_days: int = 365  # a wiki page without a review marker goes stale after this


class OwnershipSettings(Section):
    weights: dict[EvidenceKind, float] = {
        "codeowners": 0.9,
        "readme": 0.6,
        "catalog": 0.4,
        "assignee": 0.15,
        "chat": 0.2,
    }
    half_life_days: int = 730
    max_person_claims: int = 3  # ticket assignees listed after the team claims
    stale_factor: float = 0.5  # confidence factor of a claim resting only on stale evidence
    disputed_factor: float = 0.5
    confidence_digits: int = 3
    chat_detail_chars: int = 160
    ask_when_unclear: str = "eng-all"  # route_request points here when every team claim is stale


class AppSettings(Section):
    port: int = 8790
    public_host: str = "app"  # how the other systems reach the app on the Compose network

    @property
    def public_url(self) -> str:
        return f"http://{self.public_host}:{self.port}"


class McpSettings(Section):
    directory_timeout: float = 10
    redmine_timeout: float = 20
    source_error_chars: int = 300  # how much of a Redmine, Gitea or BookStack error the model sees
    gitea_org: str = "foo"  # a repo named without an owner is in this org
    gitea_timeout: float = 30
    gitea_file_chars: int = 20000  # how much of a file get_file returns
    gitea_diff_chars: int = 20000  # how much of a pull request's diff get_pull_request returns
    gitea_pulls_listed: int = 30
    bookstack_timeout: float = 20
    register_timeout: float = 60


class CoworkersSettings(Section):
    templates_dir: Path = ROOT / "templates"
    # Every coworker's LLM unless its template names its own model.
    service: str = "OpenAI"  # the LLM service's name in the Agents plugin
    model: str = "gpt-5.4-mini"
    # The plugin authorises Accept/Reject against its default bot when the webapp names none, so
    # it must be usable everywhere: the front door. Empty means "the first bot".
    default_bot: str = "assistant"
    mattermost_timeout: float = 30
    error_chars: int = 300


class FormSettings(Section):
    trigger: str = "coworker"
    team: str = "foo"
    name_max_chars: int = 22  # Mattermost's limit for a (bot) username
    display_name_max_chars: int = 64
    instructions_max_chars: int = 3000  # Mattermost's limit for a dialog textarea
    command_token: str  # secret, written to .env by `setup command`


class TracingSettings(Section):
    enabled: bool = True  # the test suite turns it off
    environment: str = "development"
    # Continue the plugin's trace from _meta and open no fastmcp spans.
    fastmcp_mode: Literal["native", "propagation_only", "off"] = "propagation_only"
    # FastAPI's request spans have no parent and would stop fastmcp continuing the plugin's trace.
    fastapi_spans: bool = False
    redacted: str = "[credential redacted]"
    plugin_otlp_endpoint: str = "host.docker.internal:4317"  # the OTel collector, from Mattermost


class PromptsSettings(Section):
    label: str = "production"
    cache_seconds: int = 300


class EvalsSettings(Section):
    datasets_file: Path = ROOT / "evals" / "datasets.json"  # loaded into Langfuse by `setup evals`
    judge_file: Path = ROOT / "evals" / "judge.json"
    chat_poll_seconds: int = 3
    chat_timeout_seconds: int = 180
    chat_stable_polls: int = 3  # a thread has settled when no reply changed for this many polls
    demo_team: str = "foo"
    # Ours, made by `setup coworkers`. Every coworker serves test_channel (the agent evals and
    # the demo post there); only the front door serves closed_channel (the refused hand-off).
    test_channel: str = "coworker-demo"
    closed_channel: str = "coworker-demo-closed"
    sync_poll_seconds: float = 1
    sync_timeout_seconds: int = 90  # the Mattermost catch-up runs every 60s
    detail_chars: int = 150
    top_urls_shown: int = 3
    score_comment_chars: int = 500


class SyncSettings(Section):
    hook_name: str = "foo-coworkers-sync"  # our webhooks' name in BookStack
    max_body_bytes: int = 5_000_000
    max_attempts: int = 8  # Celery retries a failed sync task with backoff ...
    retry_base_seconds: int = 15
    retry_max_seconds: int = 1800
    mm_catchup_seconds: int = 60
    mm_reconnect_seconds: float = 5
    mm_overlap_seconds: int = 30  # catch-up reads this far behind its cursor
    crawl_incremental_hours: int = 3
    crawl_full_days: int = 28
    register_timeout: float = 30
    bookstack_admin_email: str = "admin@example.com"  # webhooks are registered in the web UIs
    redmine_admin_user: str = "admin"
    bookstack_hook_timeout: int = 5  # BookStack never retries
    # secrets
    gitea_secret: str
    redmine_secret: str
    bookstack_secret: str


class CallLimits(Section):
    minute: int
    day: int


class SecuritySettings(Section):
    user_limits: CallLimits = CallLimits(minute=20, day=500)  # one person, across all coworkers
    coworker_limits: CallLimits = CallLimits(minute=60, day=5000)  # one coworker, across everyone
    classifier_url: str = "https://api.openai.com/v1/chat/completions"
    classifier_model: str = "gpt-5.4-nano"
    classifier_reasoning_effort: str = "low"
    classifier_timeout: float = 30
    classifier_workers: int = 8
    # Links on these hosts and on our four systems' *_url hosts aren't flagged. The Agents
    # plugin's own system prompt tells every bot to cite docs.mattermost.com.
    citation_trusted_hosts: list[str] = ["docs.mattermost.com"]
    listener_retry_seconds: float = 5
    scan_sample: int = 40  # `security scan`: documents classified besides the pre-filter's hits
    scan_report_chars: int = 120
    secret_files: list[Path] = [ROOT / ".env"]  # the app refuses to start while one is group/world-readable


# Never indexed, returned or acted on. The draft wiki policy "Acceptable Use of AI Tools"
# names payroll, HR cases, security and exec channels; the rest are our extras.
DENYLIST = Denylist(
    channels=frozenset(
        {"payroll", "hr-cases", "security-private", "exec-private", "team-exec-*"}
        | {"team-fin-payroll", "team-people-employee-relations"}
    ),
    books=frozenset({"people-ops-confidential"}),
    projects=frozenset({"security", "people"}),
    repos=frozenset(),
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="FOO_", env_nested_delimiter="__", env_file=ROOT / ".env", extra="ignore"
    )

    db_url: str = "postgresql+psycopg://foo:foopass@localhost:5433/foo"
    redis_url: str = "redis://localhost:6379/0"
    admin_password: str  # the seeded admins', in all four systems (bootstrap sets it)

    # *_url is what people open (every stored link and citation); *_api_url is where our code
    # calls it: the same on the host, the Compose service name in our containers.
    mm_url: str = "http://localhost:8065"
    mm_api_url: str = "http://localhost:8065"
    mm_admin_user: str = "admin"
    mm_user_password: str  # every seeded employee's, in all four systems (bootstrap sets it)

    gitea_url: str = "http://localhost:3000"
    gitea_api_url: str = "http://localhost:3000"
    gitea_admin_user: str = "foo-admin"

    bookstack_url: str = "http://localhost:6875"
    bookstack_api_url: str = "http://localhost:6875"
    bookstack_token_id: str
    bookstack_token_secret: str

    redmine_url: str = "http://localhost:3080"
    redmine_api_url: str = "http://localhost:3080"
    redmine_admin_api_key: str

    mcp_shared_secret: str  # the Agents plugin sends it to our MCP servers
    openai_api_key: str = Field(validation_alias="OPENAI_API_KEY")

    langfuse_url: str = "http://localhost:3001"
    langfuse_public_key: str
    langfuse_secret_key: str
    # Langfuse's first-start admin and project: `setup evals` logs in as it to add the judge's
    # TypeSafe connection, which the public API can't create.
    langfuse_admin_email: str = Field(validation_alias="LANGFUSE_INIT_USER_EMAIL")
    langfuse_admin_password: str = Field(validation_alias="LANGFUSE_INIT_USER_PASSWORD")
    langfuse_project_id: str = Field(validation_alias="LANGFUSE_INIT_PROJECT_ID")
    jev_api_key: str = Field(default="", validation_alias="JEV_API_KEY")  # the eval judge; optional

    app: AppSettings = AppSettings()
    knowledge: KnowledgeSettings = KnowledgeSettings()
    ownership: OwnershipSettings = OwnershipSettings()
    mcp: McpSettings = McpSettings()
    coworkers: CoworkersSettings = CoworkersSettings()
    form: FormSettings
    evals: EvalsSettings = EvalsSettings()
    tracing: TracingSettings = TracingSettings()
    prompts: PromptsSettings = PromptsSettings()
    sync: SyncSettings
    security: SecuritySettings = SecuritySettings()
    denylist: Denylist = DENYLIST


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]  # the secrets come from the environment
