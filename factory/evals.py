"""Evals: is the factory getting better or worse?

    python -m factory.evals stations [intake|plan|signal]   # golden cases, calls Claude (costs money)
    python -m factory.evals outcomes                 # how real tasks went, from plans/ (free)

Station evals run each golden case in evals/<station>/ through the real
prompt and model, then check properties of the result (not exact text).
Run them after changing a prompt, the model or the policy.

Outcome evals summarize real work: tasks merged, first-try pass rate,
how often you had to step in, failures.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

from factory import policy

ROOT = Path(__file__).resolve().parent.parent
EVALS_DIR = ROOT / "evals"
PASS_BAR = 0.8  # share of cases that must pass


def _text(obj) -> str:
    return json.dumps(obj).lower()


def check_spec(spec: dict, expect: dict) -> list[str]:
    """Return failed checks for one intake case (empty = pass)."""
    fails = []
    qs = spec["open_questions"]
    status = "needs-answers" if qs else "ready"
    if not spec["must_haves"]:
        fails.append("no must-haves")
    if not spec["done_when"]:
        fails.append("no done-when checklist")
    if len(qs) > min(3, expect.get("max_questions", 3)):
        fails.append(f"{len(qs)} questions (max {expect.get('max_questions', 3)})")
    if len(qs) < expect.get("min_questions", 0):
        fails.append(f"{len(qs)} questions (min {expect['min_questions']})")
    if "status" in expect and status != expect["status"]:
        fails.append(f"status {status}, expected {expect['status']}")
    if len(spec["must_haves"]) < expect.get("must_have_min", 1):
        fails.append(f"only {len(spec['must_haves'])} must-haves")
    whole = _text(spec)
    for group in expect.get("mention_any", []):
        if not any(word in whole for word in group):
            fails.append(f"never mentions {' / '.join(group)}")
    musts = _text(spec["must_haves"])
    for word in expect.get("must_haves_must_not_mention", []):
        if word in musts:
            fails.append(f"scope creep: '{word}' in must-haves")
    return fails


def check_plan(plan: dict, expect: dict) -> list[str]:
    """Return failed checks for one planning case (empty = pass)."""
    fails = []
    tasks = plan["tasks"]
    if not expect.get("min_tasks", 1) <= len(tasks) <= expect.get("max_tasks", 99):
        fails.append(f"{len(tasks)} tasks (expected {expect.get('min_tasks', 1)}-{expect.get('max_tasks', 99)})")
    if plan["uncovered"]:
        fails.append(f"uncovered: {plan['uncovered']}")
    for t in tasks:
        if t["estimated_changed_lines"] > policy.MAX_CHANGED_LINES:
            fails.append(f"task {t['id']} too big ({t['estimated_changed_lines']} lines)")
        if not t["acceptance"] or not t["tests"]:
            fails.append(f"task {t['id']} has no acceptance checks or tests")
    if tasks and tasks[0]["depends_on"]:
        fails.append("first task has dependencies")
    flags = {f for t in tasks for f in t["risk_flags"]}
    for f in expect.get("flags_required", []):
        if f not in flags:
            fails.append(f"missed risk flag: {f}")
    for f in expect.get("flags_forbidden", []):
        if f in flags:
            fails.append(f"wrong risk flag: {f}")
    if expect.get("no_flags") and flags:
        fails.append(f"unexpected flags: {sorted(flags)}")
    return fails


def check_signal(entry: dict, expect: dict) -> list[str]:
    fails = []
    if "kind" in expect and entry["kind"] != expect["kind"]:
        fails.append(f"kind {entry['kind']}, expected {expect['kind']}")
    if "status" in expect and entry["status"] != expect["status"]:
        fails.append(f"status {entry['status']}, expected {expect['status']}")
    if "status_in" in expect and entry["status"] not in expect["status_in"]:
        fails.append(f"status {entry['status']}, expected one of {expect['status_in']}")
    return fails


def run_signal_case(case: dict) -> dict:
    import tempfile

    from factory.signal import load_rubric, score_file
    with tempfile.TemporaryDirectory() as d:
        fb = Path(d) / "feedback.txt"
        fb.write_text(case["feedback"])
        return score_file(fb, load_rubric(), ledger=Path(d) / "ledger.jsonl")


def run_stations(which: list[str]) -> bool:
    from factory.intake import draft_spec
    from factory.plan import draft_plan

    ok = True
    for station in which:
        cases = sorted((EVALS_DIR / station).glob("*.json"))
        passed = 0
        for case_path in cases:
            case = json.loads(case_path.read_text())
            try:
                if station == "intake":
                    fails = check_spec(draft_spec(case["note"]), case["expect"])
                elif station == "signal":
                    fails = check_signal(run_signal_case(case), case["expect"])
                else:
                    fails = check_plan(draft_plan(case["spec"], case["slug"]), case["expect"])
            except Exception as e:  # noqa: BLE001 - a crash is a failed case
                fails = [f"error: {e}"]
            passed += not fails
            print(f"  {'PASS' if not fails else 'FAIL'} {station}/{case_path.stem}"
                  + ("" if not fails else ": " + "; ".join(fails)))
        rate = passed / len(cases) if cases else 1.0
        print(f"{station}: {passed}/{len(cases)} passed ({rate:.0%}, bar {PASS_BAR:.0%})")
        ok &= rate >= PASS_BAR
    return ok


def outcomes(plans_dir: Path = ROOT / "plans") -> dict:
    tasks = [t for p in sorted(plans_dir.glob("*.json")) for t in json.loads(p.read_text())["tasks"]]
    built = [t for t in tasks if t.get("session")]
    merged = [t for t in tasks if t["status"] == "merged"]
    first_try = [t for t in built if t.get("outcome") == "satisfied"]
    return {
        "tasks": len(tasks),
        "built": len(built),
        "merged": len(merged),
        "auto_merged_share": round(sum(t["merge"] == "auto" for t in merged) / len(merged), 2) if merged else None,
        "grader_first_pass_share": round(len(first_try) / len(built), 2) if built else None,
        "needed_you": sum(t["merge"] == "review" for t in built),
        "failed": sum(t["status"] in {"failed", "checks_failed"} for t in tasks),
    }


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["stations"]:
        which = argv[1:] or ["intake", "plan", "signal"]
        raise SystemExit(0 if run_stations(which) else 1)
    if argv[:1] == ["outcomes"]:
        print(json.dumps(outcomes(), indent=2))
        return
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
