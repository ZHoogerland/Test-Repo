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
