"""The webhook receiver (D-09): ``POST /hooks/<gitea|redmine|bookstack>``. It verifies the
signature or secret, records which items changed in ``sync.events`` and answers 200. No
processing happens in the request, so a slow index can never fail BookStack's or
Redmine's single delivery attempt."""

from __future__ import annotations

import json
import logging
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit

import psycopg

from foo_coworkers.settings import Settings
from foo_coworkers.sync import events
from foo_coworkers.sync.webhooks import HOOKS

log = logging.getLogger(__name__)

PATH_PREFIX = "/hooks/"


class Receiver(ThreadingHTTPServer):
    def __init__(self, settings: Settings) -> None:
        super().__init__((settings.sync.bind_host, settings.sync.port), Handler)
        self.settings = settings
        self.secrets = {
            "gitea": settings.sync.gitea_secret,
            "redmine": settings.sync.redmine_secret,
            "bookstack": settings.sync.bookstack_secret,
        }


class Handler(BaseHTTPRequestHandler):
    server: Receiver

    def do_POST(self) -> None:  # noqa: N802  (the name http.server calls)
        self.send_response(self._receive())
        self.end_headers()

    def _receive(self) -> HTTPStatus:
        url = urlsplit(self.path)
        source = url.path.removeprefix(PATH_PREFIX)
        hook = HOOKS.get(source) if url.path.startswith(PATH_PREFIX) else None
        if hook is None:
            return HTTPStatus.NOT_FOUND
        length = int(self.headers.get("Content-Length", 0))
        if length > self.server.settings.sync.max_body_bytes:
            return HTTPStatus.REQUEST_ENTITY_TOO_LARGE
        body = self.rfile.read(length)
        headers = dict(self.headers.items())
        if not hook.verified(headers, dict(parse_qsl(url.query)), body, self.server.secrets[source]):
            log.warning("%s webhook with a bad signature or secret", source)
            return HTTPStatus.UNAUTHORIZED
        try:
            found = hook.events(headers, json.loads(body))
        except (ValueError, KeyError, TypeError) as error:
            log.warning("%s webhook not understood: %r", source, error)
            return HTTPStatus.BAD_REQUEST
        if found:
            with psycopg.connect(self.server.settings.db_url, autocommit=True) as conn:
                events.record(conn, found)
        return HTTPStatus.OK

    def log_message(self, message_format: str, *args: object) -> None:
        log.info("%s %s", self.address_string(), message_format % args)


def serve(settings: Settings) -> None:
    with Receiver(settings) as server:
        log.info(
            "receiving webhooks on http://%s:%d%s<source>",
            settings.sync.bind_host,
            settings.sync.port,
            PATH_PREFIX,
        )
        server.serve_forever()
