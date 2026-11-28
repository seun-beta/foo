"""Spike driver: post as lee.kowalski, wait for @d19-probe, print what the stub's whereami saw.

    python3 spikes/d19_identity/drive.py dm|channel "<message>" [--root POST_ID] [--accept-after SECONDS]
"""
import argparse, json, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / ".claude/skills/mattermost-agents/scripts"))
sys.path.insert(0, str(ROOT / ".claude/skills/foo-env/scripts"))
from plugin_api import pcall
from foo_api import call

LEE, BOT = "9p7o5ont5f8yi85z9ti67fd5po", "b5ryh86cfjnwf83bj7do9tgtwy"
LOG = ROOT / ".local/d19_stub.jsonl"


def channel_for(where: str) -> str:
    if where == "dm":
        return call("mm", "POST", "/channels/direct", [LEE, BOT], as_user="lee.kowalski")["id"]
    return (ROOT / ".local/d19/test_channel_id").read_text().strip()


def run(where: str, message: str, root: str | None = None, accept_after: float | None = None) -> dict:
    start = LOG.stat().st_size if LOG.exists() else 0
    body = {"channel_id": channel_for(where), "message": message}
    if root:
        body["root_id"] = root
    p = call("mm", "POST", "/posts", body, as_user="lee.kowalski")
    thread_root = root or p["id"]
    accepted, reply = False, None
    for _ in range(40):
        time.sleep(2)
        posts = call("mm", "GET", f"/posts/{thread_root}/thread", as_user="lee.kowalski")["posts"]
        bots = sorted([x for x in posts.values() if x["user_id"] == BOT and x["create_at"] > p["create_at"]], key=lambda x: x["create_at"])
        if not bots:
            continue
        bot = bots[-1]
        if accept_after is not None and not accepted and bot["props"].get("conversation_id"):
            s, conv = pcall("GET", f"/conversations/{bot['props']['conversation_id']}", user="lee.kowalski")
            pend = [b["id"] for b in conv["turns"][-1]["content"] if b["type"] == "tool_use" and b.get("status") == "pending"]
            if pend:
                time.sleep(accept_after)
                print(f"  accepting {len(pend)} pending call(s) after {accept_after}s")
                pcall("POST", f"/post/{bot['id']}/tool_call", {"accepted_tool_ids": pend}, user="lee.kowalski")
                accepted = True
                continue
        if bot["message"].strip() and not bot["props"].get("streaming"):
            reply = bot["message"]
            break
    new = LOG.read_text()[start:].splitlines() if LOG.exists() else []
    calls = [json.loads(l) for l in new if '"tool": "whereami"' in l]
    return {"post_id": p["id"], "thread_root": thread_root, "reply": reply, "calls": calls}


def show(name: str, out: dict) -> None:
    print(f"=== {name}  (post {out['post_id']}, thread {out['thread_root']})")
    for c in out["calls"]:
        r = c["resolution"]
        print(f"  _meta: resolved={r['resolved']} channel={r['channel_id']} type={r['channel_type']} bot={r['bot_id']} user_matches_header={r['user_matches_header']}")
    if not out["calls"]:
        print("  (no whereami call reached the stub)")
    print(f"  bot reply: {(out['reply'] or '')[:200]!r}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("where", choices=["dm", "channel"])
    ap.add_argument("message")
    ap.add_argument("--root")
    ap.add_argument("--accept-after", type=float)
    a = ap.parse_args()
    show(f"{a.where}: {a.message[:50]}", run(a.where, a.message, a.root, a.accept_after))
