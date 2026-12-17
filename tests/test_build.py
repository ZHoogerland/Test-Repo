import json
from pathlib import Path

from factory import policy
from factory.build import branch_name, next_task, pr_body, rubric, sync


def task(i, status="todo", deps=(), optional=False, merge="auto", too_big=False):
    return {"id": i, "title": f"t{i}", "description": "d", "files": [], "tests": [],
            "acceptance": [f"check {i}"], "depends_on": list(deps), "optional": optional,
            "status": status, "merge": merge, "estimated_changed_lines": 50,
            "risk_flags": [] if merge == "auto" else ["secrets"],
            "too_big": too_big}


def plans(*task_lists):
    return [(Path(f"plans/000{n}-p.json"), {"tasks": ts}) for n, ts in enumerate(task_lists, 1)]


def test_picks_first_todo_with_merged_deps():
    _, _, t = next_task(plans([task(1, "merged"), task(2, deps=[1]), task(3, deps=[2])]))
    assert t["id"] == 2


def test_one_in_flight_per_plan_and_failed_blocks():
    picked = next_task(plans([task(1, "pr_open"), task(2)], [task(1, "failed"), task(2)], [task(1)]))
    assert picked[0].stem == "0003-p"


def test_optional_waits_and_too_big_skipped():
    assert next_task(plans([task(1, optional=True), task(2, too_big=True)])) is None
    _, _, t = next_task(plans([task(1, "merged"), task(2, optional=True)]))
    assert t["id"] == 2


def test_rubric_and_pr_body():
    t = task(4, merge="review")
    t["branch"] = branch_name(Path("plans/0001-walk.json"), t)
    assert t["branch"] == "factory/0001-walk-task-4"
    r = rubric(t)
    assert "- check 4" in r and t["branch"] in r and str(policy.MAX_CHANGED_LINES) in r
    assert "Waits for your review" in pr_body(Path("plans/0001-walk.json"), t, "did it")


def test_sync_updates_from_pr_state(tmp_path, monkeypatch):
    import factory.build as b
    p = tmp_path / "0001-p.json"
    p.write_text(json.dumps({"tasks": [dict(task(1, "pr_open"), pr=7), dict(task(2, "pr_open"), pr=8)]}))
    prs = {7: {"merged_at": "2026-12-17", "state": "closed"}, 8: {"merged_at": None, "state": "open"}}
    monkeypatch.setattr(b, "repo", lambda: "o/r")
    monkeypatch.setattr(b, "github", lambda m, path, body=None: prs[int(path.rsplit("/", 1)[1])])
    assert sync(tmp_path)
    assert [t["status"] for t in json.loads(p.read_text())["tasks"]] == ["merged", "pr_open"]
