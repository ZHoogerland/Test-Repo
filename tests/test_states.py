import json

import pytest

from factory.states import InvalidPlan, InvalidTransition, transition, validate_plan


def task(i, status="todo", deps=()):
    return {"id": i, "title": "t", "description": "d", "acceptance": ["a"], "depends_on": list(deps),
            "risk_flags": [], "estimated_changed_lines": 10, "optional": False, "merge": "auto",
            "status": status}


def test_allowed_and_forbidden_transitions(tmp_path):
    import factory.guard as g
    t = task(1)
    transition("0001-x", t, "building", branch="b")
    assert t["status"] == "building" and t["branch"] == "b"
    with pytest.raises(InvalidTransition):
        transition("0001-x", t, "merged")           # cannot skip inspection
    transition("0001-x", t, "pr_open", pr=3)
    transition("0001-x", t, "merged")
    with pytest.raises(InvalidTransition):
        transition("0001-x", t, "todo")             # merged is final
    log = [json.loads(line) for line in g.AUDIT_LOG.read_text().splitlines()]
    assert [e["new"] for e in log] == ["building", "pr_open", "merged"]


def test_validate_plan():
    validate_plan({"tasks": [task(1), task(2, deps=[1])]})
    for bad in ({"tasks": []}, {"tasks": [task(2)]}, {"tasks": [task(1, deps=[1])]},
                {"tasks": [task(1, status="shipped")]}):
        with pytest.raises(InvalidPlan):
            validate_plan(bad)
