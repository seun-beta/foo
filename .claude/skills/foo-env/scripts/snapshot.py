#!/usr/bin/env python3
"""Dump the four systems' content to .local/snapshot/*.jsonl for offline grep/analysis.

    python3 .claude/skills/foo-env/scripts/snapshot.py

Writes posts.jsonl (Mattermost, incl. private channels), pages.jsonl (BookStack),
issues.jsonl (Redmine, all statuses), repos.jsonl (Gitea, with file contents).
Read-only. Takes ~1 minute.
"""
import datetime
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from foo_api import LOCAL, call  # noqa: E402

OUT = LOCAL / "snapshot"


def mm_posts(f):
    users: dict[str, str] = {}

    def uname(uid):
        if uid not in users:
            try:
                users[uid] = call("mm", "GET", f"/users/{uid}")["username"]
            except Exception:
                users[uid] = uid
        return users[uid]

    n = 0
    for t in call("mm", "GET", "/teams"):
        chans, page = [], 0
        while batch := call("mm", "GET", f"/teams/{t['id']}/channels?per_page=200&page={page}"):
            chans += batch
            page += 1
        chans += call("mm", "GET", f"/teams/{t['id']}/channels/private?per_page=200")
        for c in chans:
            if not c.get("total_msg_count"):
                continue
            d = call("mm", "GET", f"/channels/{c['id']}/posts?per_page=200")
            for pid in reversed(d["order"]):
                p = d["posts"][pid]
                ts = datetime.datetime.fromtimestamp(p["create_at"] / 1000, datetime.UTC)
                f.write(json.dumps({
                    "team": t["name"], "channel": c["name"], "channel_type": c["type"],
                    "ts": ts.strftime("%Y-%m-%d %H:%M"), "user": uname(p["user_id"]),
                    "root_id": p.get("root_id", ""), "id": p["id"], "message": p["message"],
                }) + "\n")
                n += 1
    return n


def bookstack_pages(f):
    books = {b["id"]: b["name"] for b in call("bookstack", "GET", "/books?count=500")["data"]}
    pages = call("bookstack", "GET", "/pages?count=500")["data"]
    for p in pages:
        d = call("bookstack", "GET", f"/pages/{p['id']}")
        text = d.get("markdown") or re.sub(r"<[^>]+>", " ", html.unescape(d["html"]))
        f.write(json.dumps({
            "id": p["id"], "book": books.get(p["book_id"]), "slug": p["slug"], "name": p["name"],
            "updated": p["updated_at"][:10], "owner": (d.get("owned_by") or {}).get("name"),
            "text": text,
        }) + "\n")
    return len(pages)


def redmine_issues(f):
    off, n = 0, 0
    while True:
        d = call("redmine", "GET", f"/issues.json?status_id=*&limit=100&offset={off}&sort=id")
        for i in d["issues"]:
            f.write(json.dumps(i) + "\n")
            n += 1
        off += 100
        if off >= d["total_count"]:
            return n


def gitea_repos(f):
    repos, page = [], 1
    while batch := call("gitea", "GET", f"/repos/search?limit=50&page={page}")["data"]:
        repos += batch
        page += 1
    for r in repos:
        tree = call("gitea", "GET", f"/repos/{r['full_name']}/git/trees/HEAD?recursive=true")["tree"]
        files = {}
        for t in tree:
            if t["type"] == "blob" and t["size"] < 20000:
                files[t["path"]] = call("gitea", "GET", f"/repos/{r['full_name']}/raw/{t['path']}")
        pulls = call("gitea", "GET", f"/repos/{r['full_name']}/pulls?state=all&limit=50")
        f.write(json.dumps({
            "repo": r["full_name"], "description": r["description"], "files": files,
            "pulls": [{"number": p["number"], "state": p["state"], "title": p["title"],
                       "user": p["user"]["login"], "created": p["created_at"][:10],
                       "body": p["body"]} for p in pulls],
        }) + "\n")
    return len(repos)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for name, fn in [("posts", mm_posts), ("pages", bookstack_pages),
                     ("issues", redmine_issues), ("repos", gitea_repos)]:
        with open(OUT / f"{name}.jsonl", "w") as f:
            print(f"{name}: {fn(f)}", flush=True)
    print(f"written to {OUT}")


if __name__ == "__main__":
    main()
