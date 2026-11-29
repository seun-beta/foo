"""The ``/coworker`` slash command and form (D-71): a team creates a coworker from a file
template without editing files. Creation only: no edit, delete or admin approval yet.

1. ``POST /coworker/command`` (checked by the command's token) opens a dialog whose pickers list
   only what the person can see in our index, minus restricted containers.
2. ``POST /coworker/dialog`` (with the ``state`` we signed for that person) checks the picks again,
   provisions the coworker and stores the picks in ``coworkers.form_templates``, so every later
   ``provision`` and the scheduler treat it like a file template.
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
}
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

    @classmethod
    def parse(cls, values: dict[str, Any]) -> Submission:
        return cls(
            base=str(values.get("base") or ""),
            name=str(values.get("name") or "").strip(),
            display_name=str(values.get("display_name") or "").strip(),
            **{field: picks(values.get(field)) for field in PICKERS},
        )


def picks(value: Any) -> tuple[str, ...]:
    if value is None or value == "":
        return ()
    return tuple(str(item) for item in value) if isinstance(value, list) else (str(value),)


def valid_name(name: str, limits: FormSettings) -> bool:
    return bool(NAME.fullmatch(name)) and len(name) <= limits.name_max_chars


def problems(
    submission: Submission,
    *,
    bases: set[str],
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
    if submission.base not in bases:
        errors["base"] = texts.ERRORS["base"]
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
    """The template a form row stands for: the base's instructions, model, tools and
    sources, with the form's name, owner, channels and scope."""
    channels = (
        AccessRule("allow", tuple(row.channels))
        if row.channels
        else AccessRule("block", tuple(sorted(denylist.channels)))
    )
    scope = Scope(
        sources=base.scope.sources,
        spaces=frozenset(row.spaces),
        projects=frozenset(row.projects),
        repos=base.scope.repos,
        channels=frozenset(row.scope_channels),
    )
    return replace(
        base,
        name=row.name,
        display_name=row.display_name,
        owner=row.owner,
        channels=channels,
        scope=scope,
        schedule=None,
    )


def base_templates(settings: Settings) -> dict[str, Template]:
    files = templates.load_all(settings.coworkers.templates_dir)
    return {template.name: template for template in files if template.schedule is None}


async def all_templates(settings: Settings, sessions: Sessions) -> list[Template]:
    files = templates.load_all(settings.coworkers.templates_dir)
    by_name = {template.name: template for template in files}
    async with sessions() as session:
        rows = list(await session.scalars(select(FormTemplate).order_by(FormTemplate.name)))
    return files + [form_template(row, by_name[row.base], settings.denylist) for row in rows]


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
    *, url: str, state: str, bases: list[str], visible: dict[Source, set[str]], limits: FormSettings
) -> Any:
    def element(field: str, **fields: Any) -> dict[str, Any]:
        help_text = texts.HELP[field].format(max=limits.name_max_chars)
        return {"name": field, "display_name": texts.LABELS[field], "help_text": help_text, **fields}

    def options(values: list[str] | set[str]) -> list[dict[str, str]]:
        return [{"text": value, "value": value} for value in sorted(values)]

    pickers = [
        element(field, type="select", multiselect=True, optional=True, options=options(visible[source]))
        for field, source in PICKERS.items()
    ]
    return {
        "callback_id": "coworker",
        "title": texts.TITLE,
        "introduction_text": texts.INTRODUCTION,
        "submit_label": texts.SUBMIT,
        "state": state,
        "elements": [
            element("base", type="select", options=options(bases)),
            element("name", type="text", max_length=limits.name_max_chars),
            element("display_name", type="text", max_length=limits.display_name_max_chars),
            *pickers,
        ],
    }


def scope_summary(row: FormTemplate) -> str:
    parts = {"spaces": row.spaces, "projects": row.projects, "scope_channels": row.scope_channels}
    return "; ".join(
        f"{texts.LABELS[field]}: {', '.join(values) or texts.SCOPE_ALL}" for field, values in parts.items()
    )


# --- routes ----------------------------------------------------------------------------

router = APIRouter()


def services(request: Request) -> Services:
    found: Services = request.state.services
    return found


def admin(request: Request) -> Mattermost:
    found: Mattermost = request.state.admin
    return found


@router.post("/coworker/command")
async def command(
    request: Request, services: Services = Depends(services), admin: Mattermost = Depends(admin)
) -> dict[str, str]:
    settings = services.settings
    fields = {key: values[0] for key, values in parse_qs((await request.body()).decode()).items()}
    if not hmac.compare_digest(fields.get("token", ""), settings.form.command_token):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED)
    username = await services.directory.username(fields["user_id"])
    async with services.sessions() as session:
        visible = await visible_containers(session, username, settings.denylist)
    form = dialog(
        url=settings.app.public_url + DIALOG_PATH,
        state=signed_state(fields["user_id"], settings.form.command_token),
        bases=list(base_templates(settings)),
        visible=visible,
        limits=settings.form,
    )
    body = {"trigger_id": fields["trigger_id"], "url": settings.app.public_url + DIALOG_PATH, "dialog": form}
    await admin.api("POST", "/actions/dialogs/open", body)
    return {"response_type": "ephemeral", "text": texts.OPENING}


@router.post(DIALOG_PATH)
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
        bases=set(bases),
        visible=visible,
        # Mattermost answers 400, not 404, for a username it would never allow
        name_taken=valid_name(submission.name, settings.form) and await admin.user_exists(submission.name),
        denylist=settings.denylist,
        limits=settings.form,
    )
    if errors:
        return {"errors": errors}
    row = await create(services, admin, submission, username, bases[submission.base])
    message = texts.CREATED.format(
        name=row.name, display_name=row.display_name, base=row.base, scope=scope_summary(row)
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
    )
    provisioner = await Provisioner.open(admin, services.registry())
    await provisioner.provision(form_template(row, base, services.settings.denylist))
    async with services.sessions() as session, session.begin():
        session.add(row)
    return row
