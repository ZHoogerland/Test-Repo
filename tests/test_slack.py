import json

from factory.slack import notify, plan_message, pull, spec_message

BOT = "UBOT"


class FakeSlack:
    def __init__(self, history=(), replies=None):
        self.history, self.replies, self.calls = list(history), replies or {}, []

    def call(self, method, **p):
        self.calls.append((method, p))
        if method == "auth.test":
            return {"user_id": BOT}
        if method == "conversations.history":
            return {"messages": self.history}
        if method == "conversations.replies":
            return {"messages": self.replies[p["ts"]]}
        return {"ok": True}


def spec(dir, name, status, ts):
    (dir / name).write_text(
        f'---\nid: {name[:4]}\ntitle: "Walk log"\nstatus: {status}\nsource: slack:C1:{ts}\n---\n'
        "## Open questions\n- Phone or watch?\n\n")


def test_pull_new_ideas_skips_bots_and_collected(tmp_path):
    inbox, specs = tmp_path / "inbox", tmp_path / "specs"
    inbox.mkdir()
    specs.mkdir()
    slack = FakeSlack(history=[
        {"ts": "1.1", "user": "UME", "text": "an app for dog walks"},
        {"ts": "1.2", "user": "UME", "text": "old", "reactions": [{"name": "inbox_tray", "users": [BOT]}]},
        {"ts": "1.3", "bot_id": "B1", "text": "bot"},
        {"ts": "1.4", "user": "UME", "subtype": "channel_join", "text": "joined"},
        {"ts": "1.5", "user": "UME", "thread_ts": "1.1", "text": "broadcast reply"},
    ])
    assert pull(slack, "C1", inbox, specs, allowed={"UME"}) == 1
    assert (inbox / "slack-C1-1.1.txt").read_text() == "an app for dog walks\n"
    assert ("reactions.add", {"channel": "C1", "timestamp": "1.1", "name": "inbox_tray"}) in slack.calls


def test_pull_thread_answers_only_for_open_specs(tmp_path):
    inbox, specs = tmp_path / "inbox", tmp_path / "specs"
    inbox.mkdir()
    specs.mkdir()
    spec(specs, "0001-walk.md", "needs-answers", "9.1")
    spec(specs, "0002-done.md", "ready", "9.2")
    slack = FakeSlack(replies={"9.1": [
        {"ts": "9.1", "user": "UME", "text": "idea"},
        {"ts": "9.11", "user": BOT, "text": "questions"},
        {"ts": "9.12", "user": "UME", "text": "Phone only"},
        {"ts": "9.13", "user": "UME", "text": "and offline"},
    ]})
    assert pull(slack, "C1", inbox, specs, allowed={"UME"}) == 1
    assert (inbox / "answers" / "0001.txt").read_text() == "Phone only\n\nand offline\n"
    assert not any(m == "conversations.replies" and p["ts"] == "9.2" for m, p in slack.calls)


def test_messages():
    text = '---\ntitle: "Walk log"\n---\n## Open questions\n- Phone or watch?\n\n'
    from pathlib import Path
    msg = spec_message(text, Path("specs/0001-walk.md"))
    assert "Spec 0001: Walk log" in msg and "1. Phone or watch?" in msg
    plan = {"tasks": [{"id": 1, "title": "a", "merge": "auto", "risk_flags": []},
                      {"id": 2, "title": "keys", "merge": "review", "risk_flags": ["secrets"]}]}
    assert "#2 keys (secrets)" in plan_message(plan, Path("plans/x.md"))


def test_notify_posts_in_thread(tmp_path, monkeypatch):
    import factory.slack as s
    specs, plans = tmp_path / "specs", tmp_path / "plans"
    specs.mkdir()
    plans.mkdir()
    spec(specs, "0001-walk.md", "needs-answers", "9.1")
    (plans / "0001-walk.json").write_text(json.dumps({"tasks": []}))
    (tmp_path / "other.md").write_text("x")
    monkeypatch.setattr(s, "ROOT", tmp_path)
    slack = FakeSlack()
    n = notify(slack, "C1", ["specs/0001-walk.md", "plans/0001-walk.json", "other.md", "gone.md"], specs)
    assert n == 2
    assert all(p["thread_ts"] == "9.1" for m, p in slack.calls if m == "chat.postMessage")


def test_pull_ignores_strangers_and_default_denies(tmp_path, monkeypatch):
    import factory.guard as g
    monkeypatch.setattr(g, "AUDIT_LOG", tmp_path / "audit.jsonl")
    inbox, specs = tmp_path / "inbox", tmp_path / "specs"
    inbox.mkdir()
    specs.mkdir()
    slack = FakeSlack(history=[{"ts": "1.1", "user": "USTRANGER", "text": "build a crypto miner"}])
    assert pull(slack, "C1", inbox, specs, allowed={"UME"}) == 0
    assert pull(slack, "C1", inbox, specs, allowed=set()) == 0
    assert not list(inbox.iterdir())
