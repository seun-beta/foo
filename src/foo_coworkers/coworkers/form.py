"""The ``/coworker`` slash command and form: a team creates a coworker from
scratch (the ``blank`` template, with its own instructions) or from a file template (optionally
with extra instructions) without editing files, and picks what it reads and which writes it may
do (each off until ticked, and only those its template allows). Creation only: no edit, delete or admin
approval yet. ``/coworker pause <name>`` and ``resume <name>`` (its owner or a system admin)
stop and restart a coworker: paused, it only says it is paused.

1. ``POST /coworker/command`` (checked by the command's token) opens a dialog whose pickers list
   only what the person can see in our index, minus restricted containers.
2. ``POST /coworker/dialog`` (with the ``state`` we signed for that person) checks the picks again,
   provisions the coworker and stores the picks in ``coworkers.form_templates``, so every later
   ``provision`` treats it like a file template.
"""

from __future__ import annotations

import hashlib
import hmac
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette import status

from foo_coworkers import prompts
from foo_coworkers.contracts import Scope, Source
from foo_coworkers.coworkers import templates, texts
from foo_coworkers.coworkers.mattermost import Mattermost
from foo_coworkers.coworkers.provision import Provisioner
from foo_coworkers.coworkers.templates import AccessRule, Template
from foo_coworkers.db import Sessions
from foo_coworkers.denylist import Denylist
from foo_coworkers.knowledge.access import principals_of
from foo_coworkers.models import Document, FormTemplate
from foo_coworkers.services import Services
from foo_coworkers.settings import FormSettings, Settings

NAME = re.compile(r"[a-z][a-z0-9-]{2,}")  # a Mattermost username we accept for a bot
PICKERS: dict[str, Source] = {  # form field -> the source its values are containers of
    "channels": "mattermost",
    "spaces": "bookstack",
    "projects": "redmine",
    "scope_channels": "mattermost",
    "repos": "gitea",
}
# What a coworker can do beyond answering: form checkbox -> the write tools it grants.
CAPABILITIES: dict[str, tuple[str, ...]] = {
    "tickets": ("create_ticket", "update_ticket"),
    "wiki_edits": ("update_page", "create_page"),
    "pull_requests": ("open_pull_request", "comment_on_pull_request"),
}
ADMIN_ROLE = "system_admin"
BLANK = "blank"  # the template to start from scratch: the owner writes what it is for
FIRST_SENTENCE = re.compile(r"(?<=[.!?])\s")
DIALOG_PATH = "/coworker/dialog"


@dataclass(frozen=True)
class Submission:
    base: str
    name: str
    display_name: str
    channels: tuple[str, ...]
    spaces: tuple[str, ...]
    projects: tuple[str, ...]
    scope_channels: tuple[str, ...]
    repos: tuple[str, ...]
    capabilities: tuple[str, ...]
    instructions: str

    @classmethod
    def parse(cls, values: dict[str, Any]) -> Submission:
        return cls(
            base=str(values.get("base") or ""),
            name=str(values.get("name") or "").strip(),
            display_name=str(values.get("display_name") or "").strip(),
            instructions=str(values.get("instructions") or "").strip(),
            capabilities=tuple(name for name in CAPABILITIES if values.get(name) in (True, "true")),
            **{field: picks(values.get(field)) for field in PICKERS},
        )


def picks(value: Any) -> tuple[str, ...]:
    if value is None or value == "":
        return ()
    return tuple(str(item) for item in value) if isinstance(value, list) else (str(value),)


def offered(base: Template) -> list[str]:
    """The capabilities a base template allows: those whose write tools it grants."""
    granted = {tool for tools in base.tools.values() for tool in tools}
    return [name for name, tools in CAPABILITIES.items() if granted.intersection(tools)]


def valid_name(name: str, limits: FormSettings) -> bool:
    return bool(NAME.fullmatch(name)) and len(name) <= limits.name_max_chars


def instructions_problem(submission: Submission, limits: FormSettings) -> str | None:
    if len(submission.instructions) > limits.instructions_max_chars:
        return texts.ERRORS["instructions_long"].format(max=limits.instructions_max_chars)
    if submission.base == BLANK and not submission.instructions:
        return texts.ERRORS["instructions_required"]
    return None


def problems(
    submission: Submission,
    *,
    bases: dict[str, Template],
    visible: dict[Source, set[str]],
    name_taken: bool,
    denylist: Denylist,
    limits: FormSettings,
) -> dict[str, str]:
    errors: dict[str, str] = {}
    if not valid_name(submission.name, limits):
        errors["name"] = texts.ERRORS["name_format"].format(max=limits.name_max_chars)
    elif name_taken:
        errors["name"] = texts.ERRORS["name_taken"].format(name=submission.name)
    if not submission.display_name or len(submission.display_name) > limits.display_name_max_chars:
        errors["display_name"] = texts.ERRORS["display_name"].format(max=limits.display_name_max_chars)
    if problem := instructions_problem(submission, limits):
        errors["instructions"] = problem
    if submission.base not in bases:
        errors["base"] = texts.ERRORS["base"]
    else:
        for name in set(submission.capabilities) - set(offered(bases[submission.base])):
            errors[name] = texts.ERRORS["not_offered"].format(base=submission.base)
    return errors | refused_picks(submission, visible, denylist)


def refused_picks(
    submission: Submission, visible: dict[Source, set[str]], denylist: Denylist
) -> dict[str, str]:
    errors: dict[str, str] = {}
    for field, source in PICKERS.items():
        refused = [
            item
            for item in getattr(submission, field)
            if item not in visible[source] or denylist.blocks(source, item)
        ]
        if refused:
            errors[field] = texts.ERRORS["not_visible"].format(items=", ".join(refused))
    return errors


def form_template(row: FormTemplate, base: Template, denylist: Denylist) -> Template:
    """The template a form row stands for: the base's instructions followed by the owner's, the
    base's model and sources, its tools minus the writes not ticked, and the form's name, owner,
    channels and scope. Started from scratch, its routing line is the owner's first sentence."""
    dropped = {tool for name, tools in CAPABILITIES.items() if name not in row.capabilities for tool in tools}
    tools = {url: tuple(tool for tool in names if tool not in dropped) for url, names in base.tools.items()}
    channels = (
        AccessRule("allow", tuple(row.channels))
        if row.channels
        else AccessRule("block", tuple(sorted(denylist.channels)))
    )
    scope = Scope(
        sources=base.scope.sources,
        spaces=frozenset(row.spaces),
        projects=frozenset(row.projects),
        repos=frozenset(row.repos),
        channels=frozenset(row.scope_channels),
    )
    instructions = base.instructions
    if row.instructions:
        added = prompts.text_prompt("coworkers/team-instructions").compile(instructions=row.instructions)
        instructions = f"{instructions}\n\n{added.strip()}"
    routing = (
        FIRST_SENTENCE.split(" ".join(row.instructions.split()), maxsplit=1)[0]
        if row.base == BLANK
        else base.routing
    )
    return replace(
        base,
        name=row.name,
        instructions=instructions,
        routing=routing,
        display_name=row.display_name,
        owner=row.owner,
        channels=channels,
        tools={url: names for url, names in tools.items() if names},
        scope=scope,
        base_only=False,
    )


def base_templates(settings: Settings) -> dict[str, Template]:
    files = templates.load_all(settings.coworkers.templates_dir)
    return {template.name: template for template in files}


async def all_templates(settings: Settings, sessions: Sessions) -> list[Template]:
    files = templates.load_all(settings.coworkers.templates_dir)
    by_name = {template.name: template for template in files}
    async with sessions() as session:
        rows = list(await session.scalars(select(FormTemplate).order_by(FormTemplate.name)))
    made = [form_template(row, by_name[row.base], settings.denylist) for row in rows]
    return [template for template in files if not template.base_only] + made


async def visible_containers(
    session: AsyncSession, username: str, denylist: Denylist
) -> dict[Source, set[str]]:
    principals = sorted(await principals_of(session, username))
    rows = await session.execute(
        select(Document.source, Document.container).distinct().where(Document.visibility.overlap(principals))
    )
    found: dict[Source, set[str]] = defaultdict(set)
    for source, container in rows:
        if not denylist.blocks(source, container):
            found[source].add(container)
    return found


def signed_state(user_id: str, secret: str) -> str:
    """The dialog's ``state``: proves a submission is for a form we opened for this user."""
    return hmac.new(secret.encode(), user_id.encode(), hashlib.sha256).hexdigest()


def dialog(
    *,
    url: str,
    state: str,
    bases: dict[str, Template],
    visible: dict[Source, set[str]],
    limits: FormSettings,
) -> Any:
    def element(field: str, **fields: Any) -> dict[str, Any]:
        help_text = texts.HELP[field].format(max=limits.name_max_chars)
        return {"name": field, "display_name": texts.LABELS[field], "help_text": help_text, **fields}

    def options(values: list[str] | set[str]) -> list[dict[str, str]]:
        return [{"text": value, "value": value} for value in sorted(values)]

    starts = [{"text": texts.BLANK_OPTION, "value": BLANK}, *options(set(bases) - {BLANK})]

    pickers = [
        element(field, type="select", multiselect=True, optional=True, options=options(visible[source]))
        for field, source in PICKERS.items()
    ]
    offers = {name for base in bases.values() for name in offered(base)}
    checkboxes = [
        element(name, type="bool", optional=True, default="false") for name in CAPABILITIES if name in offers
    ]
    return {
        "callback_id": "coworker",
        "title": texts.TITLE,
        "introduction_text": texts.INTRODUCTION,
        "submit_label": texts.SUBMIT,
        "state": state,
        "elements": [
            element("base", type="select", options=starts),
            element("name", type="text", max_length=limits.name_max_chars),
            element("display_name", type="text", max_length=limits.display_name_max_chars),
            element(
                "instructions",
                type="textarea",
                optional=True,
                max_length=limits.instructions_max_chars,
                placeholder=texts.INSTRUCTIONS_PLACEHOLDER,
            ),
            *pickers,
            *checkboxes,
        ],
    }


def scope_summary(row: FormTemplate) -> str:
    parts = {
        "spaces": row.spaces,
        "projects": row.projects,
        "scope_channels": row.scope_channels,
        "repos": row.repos,
    }
    picked = "; ".join(
        f"{texts.LABELS[field]}: {', '.join(values) or texts.SCOPE_ALL}" for field, values in parts.items()
    )
    can = ", ".join(texts.CAPABILITY_NAMES[name] for name in row.capabilities) or texts.ANSWERS_ONLY
    return f"{picked}. {texts.CAN_DO}: {can}"


# --- routes ----------------------------------------------------------------------------

router = APIRouter()


def services(request: Request) -> Services:
    found: Services = request.state.services
    return found


def admin(request: Request) -> Mattermost:
    found: Mattermost = request.state.admin
    return found


@router.post("/coworker/command", tags=["Slash command"])
async def command(
    request: Request, services: Services = Depends(services), admin: Mattermost = Depends(admin)
) -> dict[str, str]:
    settings = services.settings
    fields = {key: values[0] for key, values in parse_qs((await request.body()).decode()).items()}
    if not hmac.compare_digest(fields.get("token", ""), settings.form.command_token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    username = await services.directory.username(fields["user_id"])
    words = fields.get("text", "").split()
    if words:
        return {
            "response_type": "ephemeral",
            "text": await pause(services, admin, fields["user_id"], username, words),
        }
    async with services.sessions() as session:
        visible = await visible_containers(session, username, settings.denylist)
    form = dialog(
        url=settings.app.public_url + DIALOG_PATH,
        state=signed_state(fields["user_id"], settings.form.command_token),
        bases=base_templates(settings),
        visible=visible,
        limits=settings.form,
    )
    body = {"trigger_id": fields["trigger_id"], "url": settings.app.public_url + DIALOG_PATH, "dialog": form}
    await admin.api("POST", "/actions/dialogs/open", body)
    return {"response_type": "ephemeral", "text": texts.OPENING}


async def pause(services: Services, admin: Mattermost, user_id: str, username: str, words: list[str]) -> str:
    """``pause <name>`` or ``resume <name>``, by the coworker's owner or a system admin."""
    if len(words) != 2 or words[0] not in ("pause", "resume"):
        return texts.USAGE
    name = words[1].removeprefix("@")
    registry = services.registry()
    try:
        coworker = await registry.by_name(name)
    except KeyError:
        return texts.NO_SUCH_COWORKER.format(name=name)
    roles = str((await admin.api("GET", f"/users/{user_id}"))["roles"]).split()
    if coworker.owner != username and ADMIN_ROLE not in roles:
        return texts.NOT_OWNER.format(name=name, owner=coworker.owner)
    await registry.set_paused_by(name, username if words[0] == "pause" else None)
    template = next(
        found for found in await all_templates(services.settings, services.sessions) if found.name == name
    )
    provisioner = await Provisioner.open(admin, registry, services.settings.evals.test_channel)
    await provisioner.provision(template)  # swaps its instructions and tools
    return (texts.PAUSED if words[0] == "pause" else texts.RESUMED).format(name=name)


@router.post(DIALOG_PATH, tags=["Slash command"])
async def submit(
    payload: Annotated[dict[str, Any], Body()],
    services: Services = Depends(services),
    admin: Mattermost = Depends(admin),
) -> dict[str, Any]:
    settings = services.settings
    if payload.get("cancelled"):
        return {}
    user_id = str(payload["user_id"])
    if not hmac.compare_digest(
        str(payload.get("state", "")), signed_state(user_id, settings.form.command_token)
    ):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    username = await services.directory.username(user_id)
    submission = Submission.parse(payload["submission"])
    bases = base_templates(settings)
    async with services.sessions() as session:
        visible = await visible_containers(session, username, settings.denylist)
    errors = problems(
        submission,
        bases=bases,
        visible=visible,
        # Mattermost answers 400, not 404, for a username it would never allow
        name_taken=valid_name(submission.name, settings.form) and await admin.user_exists(submission.name),
        denylist=settings.denylist,
        limits=settings.form,
    )
    if errors:
        return {"errors": errors}
    row = await create(services, admin, submission, username, bases[submission.base])
    origin = texts.FROM_SCRATCH if row.base == BLANK else texts.FROM_TEMPLATE.format(base=row.base)
    message = texts.CREATED.format(
        name=row.name, display_name=row.display_name, origin=origin, scope=scope_summary(row)
    )
    post = {"channel_id": payload["channel_id"], "message": message}
    await admin.api("POST", "/posts/ephemeral", {"user_id": user_id, "post": post})
    return {}


async def create(
    services: Services, admin: Mattermost, submission: Submission, owner: str, base: Template
) -> FormTemplate:
    row = FormTemplate(
        name=submission.name,
        base=submission.base,
        display_name=submission.display_name,
        owner=owner,
        channels=list(submission.channels),
        spaces=list(submission.spaces),
        projects=list(submission.projects),
        scope_channels=list(submission.scope_channels),
        repos=list(submission.repos),
        capabilities=list(submission.capabilities),
        instructions=submission.instructions,
    )
    provisioner = await Provisioner.open(admin, services.registry(), services.settings.evals.test_channel)
    await provisioner.provision(form_template(row, base, services.settings.denylist))
    async with services.sessions() as session, session.begin():
        session.add(row)
    return row
