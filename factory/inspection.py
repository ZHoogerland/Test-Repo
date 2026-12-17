"""Inspection station: check each open factory PR, merge the safe ones.

Two steps, in two jobs, so agent-written code never runs next to secrets:

    python -m factory.inspection check results.json   # UNPRIVILEGED job: read-only token, no secrets
    python -m factory.inspection decide results.json  # PRIVILEGED job: never executes PR code

check runs the tests and lint on each open PR branch and records the results
against the exact commit tested. decide reads those results, adds the size and
risk checks from the GitHub API, and acts:

  all checks pass, nothing risky -> squash-merge (only if the PR head is still
                                    the commit that was tested) and delete the branch
  all checks pass, but risky     -> comment, label, Slack ping; you merge
  a check fails                  -> comment with the output; the task becomes
                                    checks_failed and its plan pauses; Slack ping
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from factory import policy
from factory.build import ROOT, github, load_plans, repo, save_plan, sync
from factory.guard import audit
from factory.slack import post_to_plan_thread
from factory.states import transition

# Paths in a diff that always need a person, whatever the task's flags say.
RISKY_PATHS = {
    "infra": [r"^\.github/", r"(^|/)dockerfile", r"\.tf$", r"(^|/)deploy", r"cloudbuild", r"\.ya?ml$"],
    "new_dependency": [r"(^|/)requirements[^/]*\.txt$", r"(^|/)pyproject\.toml$", r"(^|/)package(-lock)?\.json$",
                       r"(^|/)(pipfile|poetry\.lock|go\.mod|cargo\.toml|gemfile)$", r"(^|/)setup\.(py|cfg)$"],
    "secrets": [r"(^|/)\.env", r"secret", r"credential", r"token", r"\.pem$", r"\.key$"],
    "auth": [r"auth", r"login", r"permission"],
    "payments": [r"payment", r"billing", r"stripe", r"invoice"],
    # The factory never changes its own rules, tests, evals or pause state unattended.
    "factory": [r"^factory/", r"^evals/", r"^tests/", r"^scripts/", r"^audit/", r"^vision/", r"^signals/",
                r"^ruff\.toml$",
                r"^paused$", r"(^|/)conftest\.py$", r"(^|/)codeowners$"],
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


# ---------- step 1: unprivileged checks ----------

def run(cmd: list[str], timeout: int = 900) -> tuple[bool, str]:
    try:
        p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout, check=False)
        return p.returncode == 0, (p.stdout + p.stderr)[-3000:]
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout}s"


def check_branch(branch: str) -> dict:
    subprocess.run(["git", "fetch", "-q", "origin", branch], cwd=ROOT, check=True)
    subprocess.run(["git", "checkout", "-q", "--detach", "FETCH_HEAD"], cwd=ROOT, check=True)
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.strip()
    for req in sorted(ROOT.glob("projects/*/requirements.txt")):
        run([sys.executable, "-m", "pip", "install", "-q", "-r", str(req)])
    tests_ok, tests_out = run([sys.executable, "-m", "pytest", "-q"])
    lint_ok, lint_out = run(["ruff", "check", "."])
    return {"sha": sha, "tests_ok": tests_ok, "tests_out": tests_out,
            "lint_ok": lint_ok, "lint_out": lint_out}


def check_all(out: Path) -> None:
    """Runs agent-written code. Must only run where there are no secrets."""
    start = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                           check=True).stdout.strip()
    results = {}
    for path, plan in load_plans():
        for t in plan["tasks"]:
            if t["status"] == "pr_open" and t.get("branch"):
                try:
                    results[t["branch"]] = check_branch(t["branch"])
                finally:
                    subprocess.run(["git", "checkout", "-q", start], cwd=ROOT, check=True)
                print(f"{t['branch']}: tests {'ok' if results[t['branch']]['tests_ok'] else 'FAIL'}, "
                      f"lint {'ok' if results[t['branch']]['lint_ok'] else 'FAIL'}")
    out.write_text(json.dumps(results, indent=2))


# ---------- step 2: privileged decisions ----------

def comment(n: int, body: str) -> None:
    github("POST", f"/repos/{repo()}/issues/{n}/comments", {"body": body})


def act(plan_stem: str, task: dict, result: dict | None) -> str:
    n = task["pr"]
    pr = github("GET", f"/repos/{repo()}/pulls/{n}")
    head = pr["head"]["sha"]
    if pr["state"] != "open" or task.get("inspected_sha") == head:
        return "skip"
    if not result or result["sha"] != head:
        print(f"PR #{n}: head {head[:7]} was not the commit checked; waiting for the next pass")
        return "skip"
    files = github("GET", f"/repos/{repo()}/pulls/{n}/files?per_page=100")
    verdict, reasons = decide(task, files, result["tests_ok"], result["lint_ok"])
    task["inspected_sha"] = head
    link = pr["html_url"]
    why = "; ".join(reasons)

    if verdict == "merge":
        # Merge exactly the commit that was tested; GitHub refuses if the head moved.
        github("PUT", f"/repos/{repo()}/pulls/{n}/merge", {"merge_method": "squash", "sha": head})
        github("DELETE", f"/repos/{repo()}/git/refs/heads/{pr['head']['ref']}")
        transition(plan_stem, task, "merged")
        post_to_plan_thread(plan_stem, f"Merged task #{task['id']}: {task['title']} (<{link}|PR #{n}>)")
    elif verdict == "review":
        comment(n, f"Inspection passed: tests and lint are green. **Waiting for your review** ({why}).")
        github("POST", f"/repos/{repo()}/issues/{n}/labels", {"labels": ["factory:review"]})
        post_to_plan_thread(plan_stem, f"Task #{task['id']} needs you: {task['title']} ({why}). "
                                       f"<{link}|Review PR #{n}>")
    else:
        transition(plan_stem, task, "checks_failed", reason=why)
        comment(n, f"Inspection failed: {why}.\n\n"
                   f"<details><summary>Tests</summary>\n\n```\n{result['tests_out']}\n```\n</details>\n\n"
                   f"<details><summary>Lint</summary>\n\n```\n{result['lint_out']}\n```\n</details>\n\n"
                   "Its plan is paused. Fix the branch and set the task back to `pr_open`, "
                   "or close the PR and set it to `todo` to rebuild.")
        post_to_plan_thread(plan_stem, f"Task #{task['id']} failed inspection ({why}). Plan paused. "
                                       f"<{link}|PR #{n}>")
    audit("inspection", verdict, plan=plan_stem, task=task["id"], pr=n, sha=head, reasons=reasons)
    print(f"{plan_stem} #{task['id']} PR #{n}: {verdict} ({why})")
    return verdict


def decide_all(results_path: Path) -> None:
    results = json.loads(results_path.read_text()) if results_path.exists() else {}
    sync()
    for path, plan in load_plans():
        for task in plan["tasks"]:
            if task["status"] == "pr_open":
                act(path.stem, task, results.get(task.get("branch", "")))
                save_plan(path, plan)


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "check":
        check_all(Path(argv[1]))
    elif len(argv) == 2 and argv[0] == "decide":
        decide_all(Path(argv[1]))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
