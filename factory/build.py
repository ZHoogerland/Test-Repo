"""Build station: an Anthropic-hosted agent builds one planned task per run.

    python -m factory.build setup    # once: create/update the hosted agent + environment
    python -m factory.build sync     # update task statuses from their pull requests
    python -m factory.build next     # build the next ready task and open its PR
    python -m factory.build status   # print has_ready=true|false and has_open_prs=true|false

The agent gets a copy of the repo, builds the task on a branch and pushes it.
A grader checks the work against the task's acceptance list (an "outcome"),
and the agent revises until it passes or runs out of rounds. Then this script
opens the pull request, labelled factory:auto or factory:review.

Env: ANTHROPIC_API_KEY, GITHUB_REPOSITORY (owner/name), GITHUB_TOKEN (opens PRs),
FACTORY_GITHUB_TOKEN (optional; the agent's push token, defaults to GITHUB_TOKEN).
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from factory import policy
from factory.guard import audit, pause
from factory.states import IN_FLIGHT, transition, validate_plan

ROOT = Path(__file__).resolve().parent.parent
PLANS_DIR = ROOT / "plans"
STATE_FILE = Path(__file__).parent / "managed.json"
REPO_DIR = "/workspace/repo"
MODEL = "claude-opus-5-5"
SESSION_DEADLINE_SECONDS = 90 * 60
POLL_SECONDS = 20
TERMINAL_OUTCOMES = {"satisfied", "max_iterations_reached", "failed", "interrupted"}


# ---------- plans and task selection (pure, tested) ----------

def load_plans(plans_dir: Path = PLANS_DIR) -> list[tuple[Path, dict]]:
    """Every plan, validated. A broken plan is skipped (and reported), never guessed at."""
    plans = []
    for p in sorted(plans_dir.glob("*.json")):
        plan = json.loads(p.read_text())
        try:
            validate_plan(plan)
        except ValueError as e:
            print(f"Skipping {p.name}: {e}", file=sys.stderr)
            continue
        plans.append((p, plan))
    return plans


def save_plan(path: Path, plan: dict) -> None:
    path.write_text(json.dumps(plan, indent=2) + "\n")


def next_task(plans: list[tuple[Path, dict]]) -> tuple[Path, dict, dict] | None:
    """First todo task whose dependencies are merged, one task in flight per plan.

    Optional tasks wait until every required task is merged. A failed task
    blocks its plan until someone looks at it.
    """
    for path, plan in plans:
        tasks = plan["tasks"]
        if any(t["status"] in IN_FLIGHT for t in tasks):
            continue
        merged = {t["id"] for t in tasks if t["status"] == "merged"}
        required_done = all(t["status"] == "merged" for t in tasks if not t["optional"])
        for t in tasks:
            if t["status"] != "todo" or t.get("too_big"):
                continue
            if t["optional"] and not required_done:
                continue
            if set(t["depends_on"]) <= merged:
                return path, plan, t
    return None


def branch_name(plan_path: Path, task: dict) -> str:
    return f"factory/{plan_path.stem}-task-{task['id']}"


def rubric(task: dict) -> str:
    acceptance = "\n".join(f"- {a}" for a in task["acceptance"])
    return f"""# Task rubric
## Acceptance (from the plan)
{acceptance}

## Factory rules
- The work is committed on branch `{task['branch']}` and that branch is pushed to origin.
- The project's whole test suite passes, including new tests for this task's behavior.
- No test was skipped, deleted or weakened to make the suite pass.
- `git diff --shortstat origin/HEAD...HEAD` shows at most {policy.MAX_CHANGED_LINES} changed lines.
- The change implements only this task; no unrelated edits or later tasks.
- No new dependency, credential, CI or deploy change unless the task asks for one.
"""


def task_description(plan_path: Path, task: dict) -> str:
    spec = f"specs/{plan_path.stem}.md"
    plan_md = f"plans/{plan_path.stem}.md"
    return (
        f"Build task #{task['id']} of {plan_md} (spec: {spec}): {task['title']}\n\n"
        f"{task['description']}\n\n"
        f"Branch: {task['branch']}\n"
        f"Files you will likely touch: {', '.join(task['files']) or 'see plan'}\n"
        f"Tests to add: {'; '.join(task['tests']) or 'see plan'}\n"
    )


def pr_body(plan_path: Path, task: dict, summary: str) -> str:
    flags = ", ".join(task["risk_flags"]) or "none"
    verdict = ("Auto-merges once checks pass." if task["merge"] == "auto"
               else f"**Waits for your review** (risk: {flags}).")
    checks = "\n".join(f"- [ ] {a}" for a in task["acceptance"])
    return (
        f"Task #{task['id']} from `plans/{plan_path.stem}.md`.\n\n{verdict}\n\n"
        f"## Acceptance\n{checks}\n\n## Agent summary\n{summary or '_No summary._'}\n\n"
        f"Built by the factory's build station.\n"
    )


# ---------- GitHub (stdlib) ----------

def github(method: str, path: str, body: dict | None = None) -> dict | list:
    req = urllib.request.Request(
        f"https://api.github.com{path}",
        data=json.dumps(body).encode() if body is not None else None,
        method=method,
        headers={"Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
                 "Accept": "application/vnd.github+json"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else {}


def repo() -> str:
    return os.environ["GITHUB_REPOSITORY"]


def default_branch() -> str:
    return github("GET", f"/repos/{repo()}")["default_branch"]


def branch_exists(name: str) -> bool:
    try:
        github("GET", f"/repos/{repo()}/branches/{name}")
        return True
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return False
        raise


def open_pr(plan_path: Path, task: dict, summary: str) -> dict:
    pr = github("POST", f"/repos/{repo()}/pulls", {
        "title": f"[{plan_path.stem} #{task['id']}] {task['title']}",
        "head": task["branch"], "base": default_branch(),
        "body": pr_body(plan_path, task, summary),
    })
    github("POST", f"/repos/{repo()}/issues/{pr['number']}/labels",
           {"labels": [f"factory:{task['merge']}"]})
    return pr


# ---------- hosted agent ----------

def client():
    import anthropic
    return anthropic.Anthropic()


def agent_config() -> dict:
    system = (Path(__file__).parent / "prompts" / "build.md").read_text().format(
        repo_dir=REPO_DIR, max_lines=policy.MAX_CHANGED_LINES)
    return {
        "name": "factory-builder",
        "model": MODEL,
        "system": system,
        "tools": [{
            "type": "agent_toolset_20260401",
            # The sandbox is isolated and the push token never enters it, so the
            # agent runs its own commands without asking (nobody is watching).
            "default_config": {"enabled": True, "permission_policy": {"type": "always_allow"}},
            "configs": [{"name": "web_fetch", "enabled": False},
                        {"name": "web_search", "enabled": False}],
        }],
    }


def setup() -> None:
    """Create the environment and agent once; later runs update the agent in place."""
    c = client()
    state = json.loads(STATE_FILE.read_text()) if STATE_FILE.exists() else {}
    if "environment_id" not in state:
        env = c.beta.environments.create(
            name="factory-build",
            config={"type": "cloud",
                    "networking": {"type": "limited", "allow_package_managers": True,
                                   "allow_mcp_servers": False}},
        )
        state["environment_id"] = env.id
    cfg = agent_config()
    if "agent_id" in state:
        current = c.beta.agents.retrieve(state["agent_id"])
        agent = c.beta.agents.update(state["agent_id"], version=current.version, **cfg)
    else:
        agent = c.beta.agents.create(**cfg)
    state["agent_id"] = agent.id
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n")
    print(f"Agent {agent.id} (version {agent.version}), environment {state['environment_id']}")


def run_session(plan_path: Path, task: dict) -> tuple[str, str, str, str | None]:
    """Run the task to a terminal outcome. Returns (session_id, result, summary, list cost)."""
    state = json.loads(STATE_FILE.read_text())
    c = client()
    session = c.beta.sessions.create(
        agent=state["agent_id"],
        environment_id=state["environment_id"],
        async_tools={"type": "enabled"},
        title=f"{plan_path.stem} task {task['id']}: {task['title']}"[:200],
        metadata={"plan": plan_path.stem, "task": str(task["id"])},
        budget={"type": "limit",
                "max_list_cost": {"amount": task.get("budget_cents", policy.TASK_BUDGET_CENTS),
                                  "currency": "USD"}},
        resources=[{
            "type": "github_repository",
            "url": f"https://github.com/{repo()}",
            "mount_path": REPO_DIR,
            "authorization_token": os.environ.get("FACTORY_GITHUB_TOKEN") or os.environ["GITHUB_TOKEN"],
            "checkout": {"type": "branch", "name": default_branch()},
        }],
        initial_events=[{
            "type": "user.define_outcome",
            "description": task_description(plan_path, task),
            "rubric": {"type": "text", "content": rubric(task)},
            "max_iterations": policy.TASK_MAX_ITERATIONS,
        }],
    )
    print(f"Session {session.id}: https://platform.claude.com/workspaces/default/agents/sessions/{session.id}")

    # Poll instead of streaming: nothing here needs answering (tools are
    # always_allow), and polling survives dropped connections.
    deadline = time.monotonic() + SESSION_DEADLINE_SECONDS
    idle_without_outcome = 0
    result = "timeout"
    while time.monotonic() < deadline:
        time.sleep(POLL_SECONDS)
        s = c.beta.sessions.retrieve(session.id)
        results = [e.result for e in (s.outcome_evaluations or [])]
        if s.status == "idle" and results and results[-1] in TERMINAL_OUTCOMES:
            result = results[-1]
            break
        if s.status == "terminated":
            result = "terminated"
            break
        # Idle with no verdict, twice in a row: budget reached or an error.
        idle_without_outcome = idle_without_outcome + 1 if s.status == "idle" else 0
        if idle_without_outcome >= 3:
            result = "stopped"
            break
    if result == "timeout":
        c.beta.sessions.events.send(session_id=session.id, events=[{"type": "user.interrupt"}])
    final = c.beta.sessions.retrieve(session.id)
    cost = getattr(getattr(final.usage, "list_cost", None), "amount", None)
    return session.id, result, last_agent_text(c, session.id), cost


def last_agent_text(c, session_id: str) -> str:
    text = ""
    for event in c.beta.sessions.events.list(session_id=session_id):
        if event.type == "agent.message":
            parts = [b.text for b in event.content if b.type == "text"]
            if parts:
                text = "\n".join(parts)
    return text[-3000:]


# ---------- commands ----------

def sync(plans_dir: Path = PLANS_DIR) -> bool:
    """pr_open -> merged / closed, from the PRs themselves."""
    changed = False
    for path, plan in load_plans(plans_dir):
        for t in plan["tasks"]:
            if t["status"] != "pr_open":
                continue
            pr = github("GET", f"/repos/{repo()}/pulls/{t['pr']}")
            if pr["merged_at"]:
                transition(path.stem, t, "merged")
            elif pr["state"] == "closed":
                transition(path.stem, t, "closed")
            else:
                continue
            changed = True
            save_plan(path, plan)
            print(f"{path.stem} #{t['id']}: {t['status']}")
    return changed


def tamper_check(before: str, plan_stem: str, task: dict) -> bool:
    """The agent may push its task branch, nothing else. Pause if the default branch moved
    during the session with commits the factory did not make."""
    after = github("GET", f"/repos/{repo()}/branches/{default_branch()}")["commit"]["sha"]
    if after == before:
        return False
    cmp = github("GET", f"/repos/{repo()}/compare/{before}...{after}")
    foreign = [c["sha"][:7] for c in cmp.get("commits", [])
               if c["commit"]["committer"]["email"] not in TRUSTED_COMMITTERS]
    if not foreign:
        return False
    reason = (f"Default branch changed during the build of {plan_stem} #{task['id']} by commits "
              f"{', '.join(foreign)} not made by the factory or GitHub. If you pushed them, delete PAUSED.")
    pause(reason)
    print(reason, file=sys.stderr)
    return True


# Merges through GitHub (web-flow) and the factory's own state commits.
TRUSTED_COMMITTERS = {"noreply@github.com", "factory-bot@users.noreply.github.com"}


def build_next(commit_state=lambda msg: None) -> int:
    picked = next_task(load_plans())
    if not picked:
        print("Nothing ready to build.")
        return 0
    path, plan, task = picked
    attempt = task.get("attempts", 0) + 1
    transition(path.stem, task, "building", branch=branch_name(path, task), attempts=attempt)
    save_plan(path, plan)
    commit_state(f"Factory: building {path.stem} #{task['id']}")

    before = github("GET", f"/repos/{repo()}/branches/{default_branch()}")["commit"]["sha"]
    session_id, result, summary, cost = run_session(path, task)
    task.update(session=session_id, outcome=result, cost=cost)
    audit("build", "session_done", plan=path.stem, task=task["id"], session=session_id,
          outcome=result, cost=cost, attempt=attempt)
    if tamper_check(before, path.stem, task):
        transition(path.stem, task, "failed", reason="tamper check")
        save_plan(path, plan)
        return 1

    # The grader's verdict is advice, not a gate: whether code merges is decided
    # by deterministic inspection. Code only checks that a branch exists.
    if branch_exists(task["branch"]):
        pr = open_pr(path, task, summary)
        transition(path.stem, task, "pr_open", pr=pr["number"])
        print(f"Opened PR #{pr['number']} ({task['merge']}, grader: {result}): {pr['html_url']}")
    elif attempt < policy.TASK_MAX_ATTEMPTS:
        transition(path.stem, task, "todo", reason=f"no branch pushed (outcome {result}); retrying")
        print(f"No branch pushed (outcome {result}); will retry, attempt {attempt}/{policy.TASK_MAX_ATTEMPTS}")
    else:
        transition(path.stem, task, "failed", reason=f"no branch pushed after {attempt} attempts")
        print(f"Task failed after {attempt} attempts (last outcome {result})")
    save_plan(path, plan)
    return 0 if task["status"] in {"pr_open", "todo"} else 1


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    cmd = argv[0] if argv else ""
    if cmd == "setup":
        setup()
    elif cmd == "sync":
        sync()
    elif cmd == "status":
        plans = load_plans()
        print(f"has_ready={'true' if next_task(plans) else 'false'}")
        open_prs = any(t["status"] == "pr_open" for _, p in plans for t in p["tasks"])
        print(f"has_open_prs={'true' if open_prs else 'false'}")
    elif cmd == "next":
        raise SystemExit(build_next(commit_state=git_commit_push))
    else:
        raise SystemExit(__doc__)


def git_commit_push(message: str) -> None:
    """Record 'building' in the repo before the long run, so a crash is visible."""
    import subprocess

    def run(*a: str) -> None:
        subprocess.run(a, cwd=ROOT, check=True)

    run("git", "add", "plans")
    if subprocess.run(["git", "diff", "--cached", "--quiet"], cwd=ROOT, check=False).returncode:
        run("git", "commit", "-m", message)
        run("git", "pull", "--rebase")
        run("git", "push")


if __name__ == "__main__":
    main()
