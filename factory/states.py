"""The task state machine. Code, not a model, moves tasks between states.

    todo ──build──> building ──branch pushed──> pr_open ──inspection──> merged
      ^                │                           │
      └──retry─────────┤ (attempts left)           ├──> checks_failed ──you fix──> pr_open
                       └──> failed                 └──> closed ──you reopen──> todo

Every move is checked against TRANSITIONS and written to the audit trail.
A plan is validated (shape, ids, dependency order) before any station uses it.
"""

from __future__ import annotations

from factory.guard import audit

TRANSITIONS = {
    "todo": {"building"},
    "building": {"pr_open", "failed", "todo"},          # todo = automatic retry
    "pr_open": {"merged", "closed", "checks_failed"},
    "checks_failed": {"pr_open", "closed", "todo"},     # set by you after a fix
    "failed": {"todo"},                                 # set by you to rebuild
    "closed": {"todo"},
    "merged": set(),
}
IN_FLIGHT = {"building", "pr_open", "failed", "checks_failed"}  # these pause the rest of a plan

REQUIRED_TASK_KEYS = {"id", "title", "description", "acceptance", "depends_on", "risk_flags",
                      "estimated_changed_lines", "optional", "merge", "status"}


class InvalidTransition(ValueError):
    pass


class InvalidPlan(ValueError):
    pass


def transition(plan_stem: str, task: dict, new: str, **fields) -> None:
    old = task["status"]
    if new not in TRANSITIONS.get(old, set()):
        raise InvalidTransition(f"{plan_stem} #{task['id']}: {old} -> {new} is not allowed")
    task["status"] = new
    task.update(fields)
    audit("state", "transition", plan=plan_stem, task=task["id"], old=old, new=new,
          **{k: v for k, v in fields.items() if isinstance(v, (str, int, float, bool))})


def validate_plan(plan: dict) -> None:
    """Refuse to act on a plan that is malformed, out of order or in an unknown state."""
    tasks = plan.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        raise InvalidPlan("plan has no tasks")
    for i, t in enumerate(tasks, 1):
        missing = REQUIRED_TASK_KEYS - t.keys()
        if missing:
            raise InvalidPlan(f"task {i} is missing {sorted(missing)}")
        if t["id"] != i:
            raise InvalidPlan(f"task ids must be 1..n in order; found {t['id']} at position {i}")
        if t["status"] not in TRANSITIONS:
            raise InvalidPlan(f"task {i} has unknown status {t['status']!r}")
        if any(not (0 < d < i) for d in t["depends_on"]):
            raise InvalidPlan(f"task {i} depends on a task that is not earlier in the plan")
        if t["merge"] not in {"auto", "review"}:
            raise InvalidPlan(f"task {i} has unknown merge policy {t['merge']!r}")
