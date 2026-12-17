"""Planning station: break a ready spec into small, ordered PR-sized tasks.

Usage:
    python -m factory.plan specs/0001-x.md     # plan one spec
    python -m factory.plan --ready             # plan every ready spec without a plan

Writes plans/NNNN-slug.md (for reading on a phone) and plans/NNNN-slug.json
(for the build station).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from factory import policy
from factory.llm import call_json
from factory.states import validate_plan

ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = ROOT / "specs"
PLANS_DIR = ROOT / "plans"

TASK_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "description": {"type": "string"},
        "files": {"type": "array", "items": {"type": "string"}},
        "tests": {"type": "array", "items": {"type": "string"}},
        "acceptance": {"type": "array", "items": {"type": "string"}},
        "covers": {"type": "array", "items": {"type": "string"}},
        "depends_on": {"type": "array", "items": {"type": "integer"}},
        "estimated_changed_lines": {"type": "integer"},
        "risk_flags": {"type": "array", "items": {"type": "string", "enum": sorted(policy.RISK_FLAGS)}},
        "optional": {"type": "boolean"},
    },
    "required": [
        "title", "description", "files", "tests", "acceptance", "covers",
        "depends_on", "estimated_changed_lines", "risk_flags", "optional",
    ],
    "additionalProperties": False,
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "tasks": {"type": "array", "items": TASK_SCHEMA},
        "uncovered": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["summary", "tasks", "uncovered"],
    "additionalProperties": False,
}


def spec_status(text: str) -> str | None:
    m = re.search(r"^status: (\S+)$", text, re.M)
    return m.group(1) if m else None


def system_prompt(slug: str) -> str:
    flags = "\n".join(f"  - {k}: {v}" for k, v in policy.RISK_FLAGS.items())
    template = (Path(__file__).parent / "prompts" / "plan.md").read_text()
    return template.format(max_lines=policy.MAX_CHANGED_LINES, flags=flags, slug=slug)


def finalize(plan: dict) -> dict:
    """Number tasks and apply factory policy. The code, not the model, decides merges."""
    for i, task in enumerate(plan["tasks"], 1):
        task["id"] = i
        task["depends_on"] = [d for d in task["depends_on"] if 0 < d < i]
        task["merge"] = policy.merge_policy(task)
        task["too_big"] = task["estimated_changed_lines"] > policy.MAX_CHANGED_LINES
        task["budget_cents"] = policy.TASK_BUDGET_CENTS
        task["max_iterations"] = policy.TASK_MAX_ITERATIONS
        task["status"] = "todo"
    validate_plan(plan)
    return plan


def render_plan(plan: dict, spec_name: str) -> str:
    tasks = plan["tasks"]
    review = [t for t in tasks if t["merge"] == "review"]
    lines = [
        "---",
        f"spec: {spec_name}",
        f"created: {date.today().isoformat()}",
        f"tasks: {len(tasks)}",
        f"needs_review: {len(review)}",
        "---",
        "",
        f"# Plan for {spec_name}",
        "",
        plan["summary"],
        "",
    ]
    if review:
        lines += ["**Waits for you:** " + ", ".join(f"#{t['id']}" for t in review), ""]
    if plan["uncovered"]:
        lines += ["**Not covered by any task:**", *[f"- {u}" for u in plan["uncovered"]], ""]
    for t in tasks:
        tags = [t["merge"]]
        if t["optional"]:
            tags.append("optional")
        if t["too_big"]:
            tags.append(f"over {policy.MAX_CHANGED_LINES} lines, split before building")
        tags += t["risk_flags"]
        lines += [
            f"## {t['id']}. {t['title']}",
            f"`{' · '.join(tags)}` · ~{t['estimated_changed_lines']} lines"
            + (f" · after #{', #'.join(map(str, t['depends_on']))}" if t["depends_on"] else ""),
            "",
            t["description"],
            "",
            "**Acceptance**",
            *[f"- [ ] {a}" for a in t["acceptance"]],
            "",
        ]
    return "\n".join(lines)


def draft_plan(spec_text: str, slug: str) -> dict:
    return finalize(call_json(system_prompt(slug), f"<spec>\n{spec_text}\n</spec>", PLAN_SCHEMA, effort="high"))


def plan_spec(spec_path: Path) -> Path:
    text = spec_path.read_text()
    if spec_status(text) != "ready":
        raise RuntimeError(f"{spec_path.name} is not ready (status: {spec_status(text)}).")
    plan = draft_plan(text, spec_path.stem[5:])
    PLANS_DIR.mkdir(exist_ok=True)
    md = PLANS_DIR / f"{spec_path.stem}.md"
    md.write_text(render_plan(plan, spec_path.stem))
    (PLANS_DIR / f"{spec_path.stem}.json").write_text(json.dumps(plan, indent=2) + "\n")
    review = sum(t["merge"] == "review" for t in plan["tasks"])
    print(f"Wrote {md.relative_to(ROOT)}: {len(plan['tasks'])} tasks, {review} wait for review")
    return md


def unplanned_ready_specs(specs_dir: Path = SPECS_DIR, plans_dir: Path = PLANS_DIR) -> list[Path]:
    return [
        p for p in sorted(specs_dir.glob("[0-9][0-9][0-9][0-9]-*.md"))
        if spec_status(p.read_text()) == "ready" and not (plans_dir / f"{p.stem}.json").exists()
    ]


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="factory.plan", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("spec", nargs="?")
    parser.add_argument("--ready", action="store_true", help="Plan every ready spec without a plan")
    args = parser.parse_args(argv)
    if args.spec:
        plan_spec(Path(args.spec))
        return
    if not args.ready:
        parser.error("give a spec path or --ready")
    failures = 0
    for spec in unplanned_ready_specs():
        try:
            plan_spec(spec)
        except Exception as e:
            failures += 1
            print(f"Skipped {spec.name}: {e}", file=sys.stderr)
    if failures:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
