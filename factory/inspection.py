"""Inspection station: check each open factory PR, merge the safe ones.

    python -m factory.inspection

For every task with an open PR whose head has not been inspected yet:
  1. Size: at most policy.MAX_CHANGED_LINES changed lines.
  2. Risk: the task's own flags, plus a path check on the actual diff
     (CI, dependency manifests, anything named like auth/secret/payment...).
  3. Tests: the whole suite passes on the PR branch.
  4. Lint: ruff is clean on the changed Python files.

All checks pass and nothing risky -> squash-merge and delete the branch.
All checks pass but risky        -> comment, label, ping you in Slack; you merge.
A check fails                    -> comment with the output, task becomes
                                    checks_failed (its plan pauses), Slack ping.
"""

from __future__ import annotations

import re
import subprocess

from factory import policy
from factory.build import ROOT, github, load_plans, repo, save_plan, sync
from factory.slack import post_to_plan_thread

# Paths in a diff that always need a person, whatever the task's flags say.
RISKY_PATHS = {
    "infra": [r"^\.github/", r"(^|/)Dockerfile", r"\.tf$", r"(^|/)deploy", r"cloudbuild", r"\.ya?ml$"],
    "new_dependency": [r"(^|/)requirements[^/]*\.txt$", r"(^|/)pyproject\.toml$", r"(^|/)package(-lock)?\.json$",
                       r"(^|/)(Pipfile|poetry\.lock|go\.mod|Cargo\.toml|Gemfile)$"],
    "secrets": [r"(^|/)\.env", r"secret", r"credential", r"token", r"\.pem$", r"\.key$"],
    "auth": [r"auth", r"login", r"permission"],
    "payments": [r"payment", r"billing", r"stripe", r"invoice"],
    "factory": [r"^factory/", r"^evals/"],  # the factory never rewrites its own rules unattended
}


def path_risks(files: list[str]) -> set[str]:
    found = set()
    for f in files:
        low = f.lower()
        for flag, patterns in RISKY_PATHS.items():
            if any(re.search(p, low) for p in patterns):
                found.add(flag)
    return found


def decide(task: dict, files: list[dict], tests_ok: bool, lint_ok: bool) -> tuple[str, list[str]]:
    """Return ('merge' | 'review' | 'fail', reasons)."""
    reasons = []
    changed = sum(f["additions"] + f["deletions"] for f in files)
    if not tests_ok:
        reasons.append("tests failed")
    if not lint_ok:
        reasons.append("lint failed")
    if changed > policy.MAX_CHANGED_LINES:
        reasons.append(f"{changed} changed lines (limit {policy.MAX_CHANGED_LINES})")
    if reasons:
        return "fail", reasons
    risks = set(task.get("risk_flags", [])) | path_risks([f["filename"] for f in files])
    if task.get("merge") == "review" or risks:
        return "review", [f"risk: {', '.join(sorted(risks)) or 'planned for review'}"]
    return "merge", [f"{changed} changed lines, tests and lint pass"]


def run(cmd: list[str], timeout: int = 900) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)
        return p.returncode == 0, (p.stdout + p.stderr)[-3000:]
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"


def check_branch(branch: str, py_files: list[str]) -> tuple[bool, str, bool, str]:
    subprocess.run(["git", "fetch", "origin", branch], cwd=ROOT, check=True)
    subprocess.run(["git", "checkout", "--detach", "FETCH_HEAD"], cwd=ROOT, check=True)
    for req in sorted(ROOT.glob("projects/*/requirements.txt")):
        run(["python", "-m", "pip", "install", "-q", "-r", str(req)])
    tests_ok, tests_out = run(["python", "-m", "pytest", "-q"])
    if tests_out.strip().endswith("no tests ran") or "collected 0 items" in tests_out:
        tests_ok = False
        tests_out += "\nNo tests ran: every task ships with tests."
    existing = [f for f in py_files if (ROOT / f).exists()]
    lint_ok, lint_out = run(["ruff", "check", *existing]) if existing else (True, "no Python files changed")
    return tests_ok, tests_out, lint_ok, lint_out


def inspect_task(plan_stem: str, task: dict) -> str:
    pr = github("GET", f"/repos/{repo()}/pulls/{task['pr']}")
    if pr["state"] != "open" or task.get("inspected_sha") == pr["head"]["sha"]:
        return "skip"
    files = github("GET", f"/repos/{repo()}/pulls/{task['pr']}/files?per_page=100")
    py = [f["filename"] for f in files if f["filename"].endswith(".py") and f["status"] != "removed"]
    current = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=ROOT,
                             capture_output=True, text=True).stdout.strip()
    try:
        tests_ok, tests_out, lint_ok, lint_out = check_branch(pr["head"]["ref"], py)
    finally:
        subprocess.run(["git", "checkout", current], cwd=ROOT, check=True)
    verdict, reasons = decide(task, files, tests_ok, lint_ok)
    task["inspected_sha"] = pr["head"]["sha"]
    link = pr["html_url"]
    n = task["pr"]

    if verdict == "merge":
        github("PUT", f"/repos/{repo()}/pulls/{n}/merge",
               {"merge_method": "squash", "sha": pr["head"]["sha"]})
        github("DELETE", f"/repos/{repo()}/git/refs/heads/{pr['head']['ref']}")
        task["status"] = "merged"
        post_to_plan_thread(plan_stem, f"Merged task #{task['id']}: {task['title']} (<{link}|PR #{n}>)")
    elif verdict == "review":
        comment(n, "Inspection passed: tests and lint are green. **Waiting for your review** "
                   f"({'; '.join(reasons)}).")
        github("POST", f"/repos/{repo()}/issues/{n}/labels", {"labels": ["factory:review"]})
        post_to_plan_thread(plan_stem, f"Task #{task['id']} needs you: {task['title']} "
                                       f"({'; '.join(reasons)}). <{link}|Review PR #{n}>")
    else:
        task["status"] = "checks_failed"
        comment(n, f"Inspection failed: {'; '.join(reasons)}.\n\n"
                   f"<details><summary>Tests</summary>\n\n```\n{tests_out}\n```\n</details>\n\n"
                   f"<details><summary>Lint</summary>\n\n```\n{lint_out}\n```\n</details>\n\n"
                   "Its plan is paused. Fix the branch and set the task back to `pr_open`, "
                   "or close the PR and set it to `todo` to rebuild.")
        post_to_plan_thread(plan_stem, f"Task #{task['id']} failed inspection ({'; '.join(reasons)}). "
                                       f"Plan paused. <{link}|PR #{n}>")
    print(f"{plan_stem} #{task['id']} PR #{n}: {verdict} ({'; '.join(reasons)})")
    return verdict


def comment(n: int, body: str) -> None:
    github("POST", f"/repos/{repo()}/issues/{n}/comments", {"body": body})


def main() -> None:
    sync()
    for path, plan in load_plans():
        for task in plan["tasks"]:
            if task["status"] == "pr_open":
                inspect_task(path.stem, task)
                save_plan(path, plan)


if __name__ == "__main__":
    main()
