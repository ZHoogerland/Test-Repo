from factory import policy
from factory.inspection import decide, path_risks


def f(name, add=10, rm=0):
    return {"filename": name, "additions": add, "deletions": rm}


def test_path_risks():
    assert path_risks(["projects/walk/app.py", "projects/walk/test_app.py"]) == set()
    assert path_risks([".github/workflows/x.yml"]) == {"infra"}
    assert "new_dependency" in path_risks(["projects/walk/requirements.txt"])
    assert "secrets" in path_risks(["projects/walk/.env.example"])
    assert "factory" in path_risks(["factory/policy.py"])


def test_decide():
    safe = {"merge": "auto", "risk_flags": []}
    assert decide(safe, [f("projects/a/x.py")], True, True)[0] == "merge"
    assert decide(safe, [f("projects/a/x.py")], False, True) == ("fail", ["tests failed"])
    big = [f("projects/a/x.py", add=policy.MAX_CHANGED_LINES + 1)]
    assert decide(safe, big, True, True)[0] == "fail"
    assert decide(safe, [f("projects/a/requirements.txt")], True, True)[0] == "review"
    assert decide({"merge": "review", "risk_flags": ["auth"]}, [f("projects/a/x.py")], True, True)[0] == "review"


def test_factory_paths_always_need_review():
    for p in ["tests/conftest.py", "ruff.toml", "PAUSED", "scripts/commit-state.sh", "audit/log.jsonl",
              "vision/donation-day.rubric.json", "signals/ledger.jsonl"]:
        assert "factory" in path_risks([p]), p


def test_act_refuses_untested_head(monkeypatch):
    import factory.inspection as ins
    pr = {"state": "open", "head": {"sha": "new", "ref": "b"}, "html_url": "u"}
    monkeypatch.setattr(ins, "repo", lambda: "o/r")
    calls = []

    def fake_github(method, path, body=None):
        calls.append((method, path))
        return pr
    monkeypatch.setattr(ins, "github", fake_github)
    task = {"id": 1, "pr": 5, "merge": "auto", "risk_flags": []}
    assert ins.act("0001-x", task, {"sha": "old", "tests_ok": True, "lint_ok": True}) == "skip"
    assert not any(m == "PUT" for m, _ in calls)
