"""Register our sync webhooks in Gitea, BookStack and Redmine (D-08), or take them out.

    uv run python scripts/register_webhooks.py            # create or update (idempotent)
    uv run python scripts/register_webhooks.py --remove   # remove them all

- Gitea: one webhook per org (API), signed with ``sync.gitea_secret``.
- BookStack: one webhook named ``sync.hook_name`` (web UI: BookStack has no webhook API);
  the secret goes in its URL.
- Redmine: turns on ``webhooks_enabled`` and keeps one hook of the admin user over every
  non-denylisted project (web UI: no webhook API), signed with ``sync.redmine_secret``.
  ``--remove`` deletes it and turns ``webhooks_enabled`` off again (the seed's value).

The secrets come from ``.local/settings.env`` (``FOO_SYNC__*``). Mattermost needs no
hook: the sync listener reads its websocket.
"""

from __future__ import annotations

import argparse
import asyncio
import re
from typing import Any

import httpx

from foo_coworkers.denylist import Denylist
from foo_coworkers.knowledge.clients import gitea_pages, redmine_pages
from foo_coworkers.settings import Settings, SyncSettings, get_settings
from foo_coworkers.sync.webhooks import (
    BOOKSTACK_CONTENT_EVENTS,
    BOOKSTACK_IDENTITY_EVENTS,
    GITEA_EVENTS,
    REDMINE_EVENTS,
)

BOOKSTACK_CSRF = re.compile(r'name="_token" value="([^"]+)"')
REDMINE_CSRF = re.compile(r'name="authenticity_token" value="([^"]+)"')
BOOKSTACK_HOOK_LINK = re.compile(r'/settings/webhooks/(\d+)"[^>]*>\s*([^<]+?)\s*<')
REDMINE_HOOK_ROW = re.compile(r'href="/webhooks/(\d+)/edit"')


def hook_path(source: str) -> str:
    """Our hooks are found by this path, whatever host and port they were registered with."""
    return f"/hooks/{source}"


def hook_url(settings: Settings, source: str) -> str:
    return settings.app.public_url + hook_path(source)


# --- Gitea (API) ---------------------------------------------------------------------


async def gitea(settings: Settings, remove: bool) -> None:
    sync = settings.sync
    url = hook_url(settings, "gitea")
    async with httpx.AsyncClient(
        base_url=f"{settings.gitea_api_url}/api/v1",
        auth=(settings.gitea_admin_user, settings.gitea_admin_password),
        timeout=sync.register_timeout,
    ) as http:
        for org in await gitea_pages(http, "/admin/orgs"):
            name = org["username"]
            hooks = await gitea_pages(http, f"/orgs/{name}/hooks")
            ours = [hook for hook in hooks if hook["config"]["url"].endswith(hook_path("gitea"))]
            for hook in ours:
                (await http.delete(f"/orgs/{name}/hooks/{hook['id']}")).raise_for_status()
            if remove:
                print(f"gitea {name}: removed {len(ours)} hook(s)")
                continue
            body = {
                "type": "gitea",
                "active": True,
                "events": list(GITEA_EVENTS),
                "config": {"url": url, "content_type": "json", "secret": sync.gitea_secret},
            }
            (await http.post(f"/orgs/{name}/hooks", json=body)).raise_for_status()
            print(f"gitea {name}: hook -> {url}")


# --- BookStack (web UI) --------------------------------------------------------------


async def bookstack_login(http: httpx.AsyncClient, sync: SyncSettings) -> None:
    form = {"email": sync.bookstack_admin_email, "password": sync.bookstack_admin_password}
    await post_form(http, "/login", "/login", BOOKSTACK_CSRF, "_token", form)


async def post_form(
    http: httpx.AsyncClient, page: str, action: str, csrf: re.Pattern[str], token_field: str, form: Any
) -> httpx.Response:
    """GET ``page`` for its CSRF token, then POST ``form`` (a dict or a list of pairs) to
    ``action``. A successful form post redirects; anything else is an error."""
    match = csrf.search((await http.get(page)).text)
    if match is None:
        raise RuntimeError(f"no CSRF token on {page}")
    fields: dict[str, list[str]] = {token_field: [match.group(1)]}
    for name, value in form.items() if isinstance(form, dict) else form:
        fields.setdefault(name, []).append(value)
    response = await http.post(action, data=fields)
    if response.status_code != 302:
        raise RuntimeError(f"POST {action}: {response.status_code}")
    return response


async def bookstack(settings: Settings, remove: bool) -> None:
    sync = settings.sync
    async with httpx.AsyncClient(base_url=settings.bookstack_api_url, timeout=sync.register_timeout) as http:
        await bookstack_login(http, sync)
        listing = (await http.get("/settings/webhooks")).text
        ours = [hook_id for hook_id, name in BOOKSTACK_HOOK_LINK.findall(listing) if name == sync.hook_name]
        for hook_id in ours:
            page = f"/settings/webhooks/{hook_id}/delete"
            await post_form(
                http, page, f"/settings/webhooks/{hook_id}", BOOKSTACK_CSRF, "_token", {"_method": "DELETE"}
            )
        if remove:
            print(f"bookstack: removed {len(ours)} hook(s)")
            return
        url = f"{hook_url(settings, 'bookstack')}?token={sync.bookstack_secret}"
        form = [
            ("name", sync.hook_name),
            ("endpoint", url),
            ("active", "true"),
            ("timeout", str(sync.bookstack_hook_timeout)),
            *[(f"events[{event}]", event) for event in BOOKSTACK_CONTENT_EVENTS + BOOKSTACK_IDENTITY_EVENTS],
        ]
        create = "/settings/webhooks/create"
        await post_form(http, create, create, BOOKSTACK_CSRF, "_token", form)
        print(f"bookstack: hook -> {hook_url(settings, 'bookstack')}?token=...")


# --- Redmine (web UI) ----------------------------------------------------------------


async def redmine_login(http: httpx.AsyncClient, sync: SyncSettings) -> None:
    form = {"username": sync.redmine_admin_user, "password": sync.redmine_admin_password}
    await post_form(http, "/login", "/login", REDMINE_CSRF, "authenticity_token", form)


async def redmine_project_ids(settings: Settings, denylist: Denylist) -> list[int]:
    async with httpx.AsyncClient(
        base_url=settings.redmine_api_url,
        headers={"X-Redmine-API-Key": settings.redmine_admin_api_key},
        timeout=settings.sync.register_timeout,
    ) as http:
        projects = await redmine_pages(http, "/projects.json", "projects")
    return [project["id"] for project in projects if not denylist.blocks("redmine", project["identifier"])]


async def redmine_set_enabled(http: httpx.AsyncClient, enabled: bool) -> None:
    action = "/settings/edit?tab=integrations"
    form = {"settings[webhooks_enabled]": "1" if enabled else "0"}
    await post_form(http, "/settings?tab=integrations", action, REDMINE_CSRF, "authenticity_token", form)


async def redmine(settings: Settings, remove: bool) -> None:
    sync = settings.sync
    async with httpx.AsyncClient(base_url=settings.redmine_api_url, timeout=sync.register_timeout) as http:
        await redmine_login(http, sync)
        await redmine_set_enabled(http, True)  # the hooks page answers 403 while webhooks are off
        listing = (await http.get("/webhooks")).text
        url = hook_url(settings, "redmine")
        hook_ids = REDMINE_HOOK_ROW.findall(listing)
        ours = [hook_id for hook_id in hook_ids if hook_path("redmine") in hook_row(listing, hook_id)]
        for hook_id in ours:
            await post_form(
                http,
                f"/webhooks/{hook_id}/edit",
                f"/webhooks/{hook_id}",
                REDMINE_CSRF,
                "authenticity_token",
                {"_method": "delete"},
            )
        if remove:
            await redmine_set_enabled(http, False)
            print(f"redmine: removed {len(ours)} hook(s), webhooks disabled")
            return
        form = [
            ("webhook[url]", url),
            ("webhook[secret]", sync.redmine_secret),
            ("webhook[active]", "1"),
            *[("webhook[events][]", event) for event in REDMINE_EVENTS],
            *[
                ("webhook[project_ids][]", str(project_id))
                for project_id in await redmine_project_ids(settings, settings.denylist)
            ],
        ]
        await post_form(http, "/webhooks/new", "/webhooks", REDMINE_CSRF, "authenticity_token", form)
        print(f"redmine: hook -> {url}")


def hook_row(listing: str, hook_id: str) -> str:
    """The table row of one hook on Redmine's /webhooks page."""
    end = listing.index(f'href="/webhooks/{hook_id}/edit"')
    return listing[listing.rindex("<tr", 0, end) : end]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--remove", action="store_true", help="take every sync webhook out")
    args = parser.parse_args()
    asyncio.run(register(get_settings(), args.remove))


async def register(settings: Settings, remove: bool) -> None:
    await gitea(settings, remove)
    await bookstack(settings, remove)
    await redmine(settings, remove)


if __name__ == "__main__":
    main()
