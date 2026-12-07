"""The webhook routes: ``POST /hooks/<gitea|redmine|bookstack>`` on the app. Each
verifies the signature or secret, queues one Celery task per changed item and answers 200.
No processing happens in the request, so a slow index can never fail BookStack's or
Redmine's single delivery attempt."""

from __future__ import annotations

import json
import logging

from fastapi import APIRouter, Depends, Request, Response
from starlette import status

from foo_coworkers import openapi
from foo_coworkers.settings import Settings
from foo_coworkers.sync.queue import enqueue
from foo_coworkers.sync.webhooks import HOOKS

log = logging.getLogger(__name__)

router = APIRouter()


def settings(request: Request) -> Settings:
    found: Settings = request.state.services.settings
    return found


def secret_of(source: str, settings: Settings) -> str:
    secrets = {
        "gitea": settings.sync.gitea_secret,
        "redmine": settings.sync.redmine_secret,
        "bookstack": settings.sync.bookstack_secret,
    }
    return secrets[source]


@router.post(
    "/hooks/{source}",
    tags=[openapi.WEBHOOK_TAG],
    summary=openapi.WEBHOOK_SUMMARY,
    description=openapi.WEBHOOK_DESCRIPTION,
    responses=openapi.WEBHOOK_RESPONSES,
    openapi_extra=openapi.WEBHOOK_EXTRA,
)
async def receive(source: str, request: Request, settings: Settings = Depends(settings)) -> Response:
    hook = HOOKS.get(source)
    if hook is None:
        return Response(status_code=status.HTTP_404_NOT_FOUND)
    if int(request.headers.get("content-length", 0)) > settings.sync.max_body_bytes:
        return Response(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE)
    body = await request.body()
    headers = request.headers  # case-insensitive, like the header names the hooks look up
    if not hook.verified(headers, dict(request.query_params), body, secret_of(source, settings)):
        log.warning("%s webhook with a bad signature or secret", source)
        return Response(status_code=status.HTTP_401_UNAUTHORIZED)
    try:
        found = hook.events(headers, json.loads(body))
    except (ValueError, KeyError, TypeError) as error:
        log.warning("%s webhook not understood: %r", source, error)
        return Response(status_code=status.HTTP_400_BAD_REQUEST)
    await enqueue(found)
    return Response(status_code=status.HTTP_200_OK)
