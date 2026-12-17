import json

from factory.evals import check_plan, check_signal, check_spec, outcomes

SPEC = {"title": "t", "slug": "s", "goal": "log dog walks", "audience": "me",
        "must_haves": ["Start a walk", "Stop a walk"], "nice_to_haves": ["share to twitter"],
        "out_of_scope": [], "done_when": ["a walk is saved"], "assumptions": [], "open_questions": []}


def test_check_spec():
    assert check_spec(SPEC, {"mention_any": [["walk"]], "status": "ready"}) == []
    fails = check_spec({**SPEC, "must_haves": ["Share to twitter"]},
                       {"must_haves_must_not_mention": ["twitter"], "status": "needs-answers"})
    assert any("scope creep" in f for f in fails) and any("status" in f for f in fails)


def test_check_plan():
    t = {"id": 1, "estimated_changed_lines": 50, "acceptance": ["a"], "tests": ["t"],
         "depends_on": [], "risk_flags": ["secrets"]}
    plan = {"tasks": [t], "uncovered": []}
    assert check_plan(plan, {"flags_required": ["secrets"]}) == []
    assert check_plan(plan, {"no_flags": True, "min_tasks": 2})


def test_outcomes(tmp_path):
    tasks = [{"status": "merged", "merge": "auto", "session": "s1", "outcome": "satisfied"},
             {"status": "pr_open", "merge": "review", "session": "s2", "outcome": "max_iterations_reached"},
             {"status": "todo", "merge": "auto"}]
    (tmp_path / "0001-x.json").write_text(json.dumps({"tasks": tasks}))
    o = outcomes(tmp_path)
    assert o["merged"] == 1 and o["grader_first_pass_share"] == 0.5 and o["needed_you"] == 1


def test_check_signal():
    assert check_signal({"kind": "bug", "status": "proposed"}, {"kind": "bug", "status": "proposed"}) == []
    assert check_signal({"kind": "feature", "status": "parked"}, {"status_in": ["noted"]})
