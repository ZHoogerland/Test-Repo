"""Slack front door for the factory.

    python -m factory.slack pull              # Slack -> inbox/
    python -m factory.slack notify FILE...    # changed specs/plans -> Slack threads

pull:
  - A new top-level message in the factory channel becomes
    inbox/slack-<channel>-<ts>.txt, and gets an :inbox_tray: reaction.
  - A reply in the thread of a spec that still has open questions becomes
    inbox/answers/NNNN.txt (several replies are joined), and gets the reaction.
  The reaction is the "already collected" marker, so pulls are idempotent.

notify:
  Posts in the idea's thread when its spec is written or revised, and when
  its plan is ready.

Only messages from SLACK_ALLOWED_USERS (comma-separated Slack user IDs) are
collected; everyone else is ignored, so nobody else in the channel can steer
what gets built. With no allowlist set, nothing is collected.

Env: SLACK_BOT_TOKEN, SLACK_CHANNEL_ID, SLACK_ALLOWED_USERS. Bot scopes: channels:history
(groups:history for a private channel), chat:write, reactions:write.
Uses only the standard library.
"""

from __future__ import annotations

import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from factory.guard import audit

ROOT = Path(__file__).resolve().parent.parent
INBOX_DIR = ROOT / "inbox"
SPECS_DIR = ROOT / "specs"
PLANS_DIR = ROOT / "plans"
COLLECTED = "inbox_tray"
IGNORED_SUBTYPES = {"channel_join", "channel_leave", "channel_topic", "channel_purpose",
                    "channel_name", "bot_message", "message_deleted", "message_changed"}


class Slack:
    def __init__(self, token: str):
        self.token = token

    def call(self, method: str, **params) -> dict:
        get = method in {"conversations.history", "conversations.replies", "auth.test"}
        url = f"https://slack.com/api/{method}"
        headers = {"Authorization": f"Bearer {self.token}"}
        if get:
            req = urllib.request.Request(f"{url}?{urllib.parse.urlencode(params)}", headers=headers)
        else:
            headers["Content-Type"] = "application/json; charset=utf-8"
            req = urllib.request.Request(url, data=json.dumps(params).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.load(resp)
        if not data.get("ok") and data.get("error") != "already_reacted":
            raise RuntimeError(f"Slack {method} failed: {data.get('error')}")
        return data


def _collected(msg: dict, bot_user: str) -> bool:
    return any(r["name"] == COLLECTED and bot_user in r.get("users", []) for r in msg.get("reactions", []))


def _from_person(msg: dict) -> bool:
    return not msg.get("bot_id") and msg.get("subtype") not in IGNORED_SUBTYPES and bool(msg.get("text", "").strip())


def _frontmatter(text: str, key: str) -> str | None:
    m = re.search(rf"^{key}: (.+)$", text, re.M)
    return m.group(1).strip() if m else None


def specs_by_thread(specs_dir: Path = SPECS_DIR) -> dict[str, Path]:
    """Map Slack thread ts -> spec, for specs that came from Slack."""
    out = {}
    for p in sorted(specs_dir.glob("[0-9][0-9][0-9][0-9]-*.md")):
        src = _frontmatter(p.read_text(), "source") or ""
        if src.startswith("slack:"):
            out[src.split(":")[2]] = p
    return out


def allowed_users() -> set[str]:
    return {u.strip() for u in os.environ.get("SLACK_ALLOWED_USERS", "").split(",") if u.strip()}


def pull(slack, channel: str, inbox: Path = INBOX_DIR, specs_dir: Path = SPECS_DIR,
         allowed: set[str] | None = None) -> int:
    allowed = allowed_users() if allowed is None else allowed
    if not allowed:
        print("SLACK_ALLOWED_USERS is not set; collecting nothing (default deny).")
        return 0
    bot_user = slack.call("auth.test")["user_id"]
    written = 0

    history = slack.call("conversations.history", channel=channel, limit=100)["messages"]
    for msg in history:
        if msg.get("thread_ts", msg["ts"]) != msg["ts"]:   # a broadcast thread reply
            continue
        if not _from_person(msg) or msg.get("user") not in allowed or _collected(msg, bot_user):
            continue
        (inbox / f"slack-{channel}-{msg['ts']}.txt").write_text(msg["text"].strip() + "\n")
        audit("slack", "idea_collected", user=msg["user"], ts=msg["ts"])
        slack.call("reactions.add", channel=channel, timestamp=msg["ts"], name=COLLECTED)
        written += 1

    for thread_ts, spec in specs_by_thread(specs_dir).items():
        if _frontmatter(spec.read_text(), "status") != "needs-answers":
            continue
        replies = slack.call("conversations.replies", channel=channel, ts=thread_ts, limit=200)["messages"]
        fresh = [m for m in replies[1:]
                 if _from_person(m) and m.get("user") in allowed and not _collected(m, bot_user)]
        if not fresh:
            continue
        answers_dir = inbox / "answers"
        answers_dir.mkdir(parents=True, exist_ok=True)
        path = answers_dir / f"{spec.name[:4]}.txt"
        existing = path.read_text() if path.exists() else ""
        path.write_text(existing + "\n\n".join(m["text"].strip() for m in fresh) + "\n")
        for m in fresh:
            slack.call("reactions.add", channel=channel, timestamp=m["ts"], name=COLLECTED)
        written += 1
    print(f"Pulled {written} item(s) from Slack.")
    return written


def github_link(path: Path) -> str | None:
    server, repo = os.environ.get("GITHUB_SERVER_URL"), os.environ.get("GITHUB_REPOSITORY")
    ref = os.environ.get("GITHUB_REF_NAME")
    if not (server and repo and ref):
        return None
    rel = path.relative_to(ROOT) if path.is_absolute() else path
    return f"{server}/{repo}/blob/{ref}/{rel.as_posix()}"


def spec_message(text: str, path: Path) -> str:
    title = json.loads(_frontmatter(text, "title") or '""')
    m = re.search(r"## Open questions\n(.*?)\n\n", text + "\n\n", re.S)
    questions = [q[2:] for q in (m.group(1).splitlines() if m else []) if q.startswith("- ")]
    link = github_link(path)
    head = f"*Spec {path.name[:4]}: {title}*" + (f" (<{link}|open>)" if link else "")
    if questions:
        qs = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
        return f"{head}\nA few questions before planning:\n{qs}\nReply in this thread to answer."
    return f"{head}\nReady. Planning it now."


def plan_message(plan: dict, path: Path) -> str:
    tasks = plan.get("tasks", [])
    review = [t for t in tasks if t.get("merge") == "review"]
    link = github_link(path)
    head = f"*Plan ready: {len(tasks)} small PRs*" + (f" (<{link}|open>)" if link else "")
    if not review:
        return f"{head}\nAll can auto-merge on green tests."
    lines = "\n".join(f"• #{t['id']} {t['title']} ({', '.join(t['risk_flags']) or 'large'})" for t in review)
    return f"{head}\nThese wait for you:\n{lines}"


def notify(slack, channel: str, files: list[str], specs_dir: Path = SPECS_DIR) -> int:
    threads = {spec.stem: ts for ts, spec in specs_by_thread(specs_dir).items()}
    sent = 0
    for f in files:
        path = (ROOT / f) if not Path(f).is_absolute() else Path(f)
        if not path.exists():
            continue
        if path.parent.name == "specs" and path.suffix == ".md" and path.stem in threads:
            text = spec_message(path.read_text(), path)
        elif path.parent.name == "plans" and path.suffix == ".json" and path.stem in threads:
            text = plan_message(json.loads(path.read_text()), path.with_suffix(".md"))
        else:
            continue
        slack.call("chat.postMessage", channel=channel, thread_ts=threads[path.stem], text=text)
        sent += 1
    print(f"Sent {sent} Slack update(s).")
    return sent


def post_to_plan_thread(plan_stem: str, text: str) -> bool:
    """Post in the Slack thread of the idea behind a plan. No-op without Slack settings."""
    token, channel = os.environ.get("SLACK_BOT_TOKEN"), os.environ.get("SLACK_CHANNEL_ID")
    if not (token and channel):
        return False
    threads = {spec.stem: ts for ts, spec in specs_by_thread().items()}
    if plan_stem not in threads:
        return False
    Slack(token).call("chat.postMessage", channel=channel, thread_ts=threads[plan_stem], text=text)
    return True


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    token, channel = os.environ.get("SLACK_BOT_TOKEN"), os.environ.get("SLACK_CHANNEL_ID")
    if not (token and channel):
        print("Slack not configured (SLACK_BOT_TOKEN / SLACK_CHANNEL_ID); skipping.")
        return
    slack = Slack(token)
    if argv[:1] == ["pull"]:
        pull(slack, channel)
    elif argv[:1] == ["notify"]:
        notify(slack, channel, argv[1:])
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
