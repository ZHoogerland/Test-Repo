from factory import policy
from factory.plan import finalize, render_plan, spec_status, system_prompt, unplanned_ready_specs


def task(**kw):
    base = dict(title="t", description="d", files=[], tests=[], acceptance=["runs"], covers=[],
                depends_on=[], estimated_changed_lines=50, risk_flags=[], optional=False)
    return {**base, **kw}


def test_code_decides_merge_policy():
    plan = finalize({"summary": "s", "uncovered": [], "tasks": [
        task(),
        task(risk_flags=["secrets"], depends_on=[1, 5]),
        task(estimated_changed_lines=policy.MAX_CHANGED_LINES + 1),
    ]})
    t1, t2, t3 = plan["tasks"]
    assert (t1["merge"], t2["merge"], t3["merge"]) == ("auto", "review", "review")
    assert t2["depends_on"] == [1]          # forward/unknown deps dropped
    assert t3["too_big"] and t1["budget_cents"] == policy.TASK_BUDGET_CENTS


def test_render_lists_review_tasks():
    plan = finalize({"summary": "s", "uncovered": ["x"], "tasks": [task(), task(risk_flags=["auth"])]})
    md = render_plan(plan, "0001-demo")
    assert "**Waits for you:** #2" in md and "needs_review: 1" in md and "- x" in md


def test_prompt_fills_placeholders():
    p = system_prompt("demo")
    assert "projects/demo/" in p and "secrets:" in p and "{" not in p


def test_unplanned_ready_specs(tmp_path):
    specs, plans = tmp_path / "s", tmp_path / "p"
    specs.mkdir()
    plans.mkdir()
    (specs / "0001-a.md").write_text("---\nstatus: ready\n---")
    (specs / "0002-b.md").write_text("---\nstatus: needs-answers\n---")
    (specs / "0003-c.md").write_text("---\nstatus: ready\n---")
    (plans / "0003-c.json").write_text("{}")
    assert [p.name for p in unplanned_ready_specs(specs, plans)] == ["0001-a.md"]
    assert spec_status("status: ready") == "ready"
