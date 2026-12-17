"""Intake station: turn a raw voice note into a markdown spec.

Usage:
    python -m factory.intake new inbox/my-idea.txt      # or pipe text on stdin
    python -m factory.intake answer specs/0001-x.md "answers to the open questions"
    python -m factory.intake inbox                      # process everything in inbox/

Hands-free inbox:
    inbox/<anything>.txt|.md      -> a new spec
    inbox/answers/<NNNN>.txt|.md  -> answers for spec NNNN, which is revised
Processed files are deleted (the spec keeps the original note).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPECS_DIR = ROOT / "specs"
INBOX_DIR = ROOT / "inbox"
NOTE_SUFFIXES = {".txt", ".md"}
PROMPT = (Path(__file__).parent / "prompts" / "intake.md").read_text()
MODEL = "claude-opus-5-5"

SPEC_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "slug": {"type": "string"},
        "goal": {"type": "string"},
        "audience": {"type": "string"},
        "must_haves": {"type": "array", "items": {"type": "string"}},
        "nice_to_haves": {"type": "array", "items": {"type": "string"}},
        "out_of_scope": {"type": "array", "items": {"type": "string"}},
        "done_when": {"type": "array", "items": {"type": "string"}},
        "assumptions": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
    },
    "required": [
        "title", "slug", "goal", "audience", "must_haves", "nice_to_haves",
        "out_of_scope", "done_when", "assumptions", "open_questions",
    ],
    "additionalProperties": False,
}


def draft_spec(note: str, previous_spec: str | None = None, answers: str | None = None) -> dict:
    """Ask Claude to turn a note (plus any earlier spec and answers) into spec fields."""
    import anthropic

    parts = [f"<voice_note>\n{note}\n</voice_note>"]
    if previous_spec:
        parts.append(f"<previous_spec>\n{previous_spec}\n</previous_spec>")
    if answers:
        parts.append(
            f"<owner_answers>\n{answers}\n</owner_answers>\n"
            "Revise the spec using these answers. Only ask new questions if still blocking."
        )

    client = anthropic.Anthropic()
    response = client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        thinking={"type": "adaptive"},
        output_config={
            "effort": "medium",
            "format": {"type": "json_schema", "schema": SPEC_SCHEMA},
        },
        system=PROMPT,
        messages=[{"role": "user", "content": "\n\n".join(parts)}],
    )
    if response.stop_reason == "refusal":
        raise SystemExit("Claude declined to draft this spec.")
    if response.stop_reason == "max_tokens":
        raise SystemExit("Spec draft was cut off (max_tokens).")
    text = next(b.text for b in response.content if b.type == "text")
    return json.loads(text)


def _bullets(items: list[str], checkbox: bool = False) -> str:
    if not items:
        return "_None._"
    mark = "- [ ] " if checkbox else "- "
    return "\n".join(mark + i for i in items)


def render_spec(spec: dict, note: str, spec_id: str, created: str | None = None) -> str:
    status = "needs-answers" if spec["open_questions"] else "ready"
    created = created or date.today().isoformat()
    return f"""---
id: {spec_id}
title: {json.dumps(spec["title"])}
status: {status}
created: {created}
updated: {date.today().isoformat()}
---

# {spec["title"]}

## Goal
{spec["goal"]}

## Who it's for
{spec["audience"]}

## Must-haves
{_bullets(spec["must_haves"])}

## Nice-to-haves
{_bullets(spec["nice_to_haves"])}

## Out of scope
{_bullets(spec["out_of_scope"])}

## Done when
{_bullets(spec["done_when"], checkbox=True)}

## Assumptions
{_bullets(spec["assumptions"])}

## Open questions
{_bullets(spec["open_questions"])}

<details>
<summary>Original voice note</summary>

<!-- voice-note:start -->
{note.strip()}
<!-- voice-note:end -->

</details>
"""


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "idea"


def next_id(specs_dir: Path = SPECS_DIR) -> str:
    nums = [int(m.group(1)) for p in specs_dir.glob("*.md") if (m := re.match(r"(\d{4})-", p.name))]
    return f"{max(nums, default=0) + 1:04d}"


def read_note_from_spec(text: str) -> str:
    m = re.search(r"<!-- voice-note:start -->\n(.*?)\n<!-- voice-note:end -->", text, re.S)
    if not m:
        raise SystemExit("Spec has no original voice note section.")
    return m.group(1)


def new_spec(note: str) -> Path:
    if not note.strip():
        raise SystemExit("Empty note.")
    spec = draft_spec(note)
    spec_id = next_id()
    path = SPECS_DIR / f"{spec_id}-{slugify(spec['slug'])}.md"
    path.write_text(render_spec(spec, note, spec_id))
    _report(path, spec)
    return path


def answer_spec(path: Path, answers: str) -> Path:
    old = path.read_text()
    note = read_note_from_spec(old)
    created = re.search(r"^created: (.+)$", old, re.M)
    spec = draft_spec(note, previous_spec=old, answers=answers)
    spec_id = path.name[:4]
    path.write_text(render_spec(spec, note, spec_id, created.group(1) if created else None))
    _report(path, spec)
    return path


def find_spec(spec_id: str, specs_dir: Path = SPECS_DIR) -> Path:
    matches = sorted(specs_dir.glob(f"{spec_id}-*.md"))
    if not matches:
        raise FileNotFoundError(f"No spec with id {spec_id}")
    return matches[0]


def inbox_items(inbox: Path = INBOX_DIR) -> tuple[list[Path], list[Path]]:
    """Return (new notes, answer files) waiting in the inbox, oldest name first."""
    def files(d: Path) -> list[Path]:
        if not d.is_dir():
            return []
        return sorted(p for p in d.iterdir() if p.is_file() and p.suffix in NOTE_SUFFIXES)

    answers = [p for p in files(inbox / "answers") if re.fullmatch(r"\d{4}", p.stem)]
    return files(inbox), answers


def process_inbox(inbox: Path = INBOX_DIR) -> int:
    """Turn inbox files into specs. A file is deleted only once its spec is written."""
    notes, answers = inbox_items(inbox)
    failures = 0
    for note in notes:
        try:
            new_spec(note.read_text())
            note.unlink()
        except (SystemExit, Exception) as e:  # keep going; leave the file for a retry
            failures += 1
            print(f"Skipped {note.name}: {e}", file=sys.stderr)
    for ans in answers:
        try:
            answer_spec(find_spec(ans.stem), ans.read_text())
            ans.unlink()
        except (SystemExit, Exception) as e:
            failures += 1
            print(f"Skipped answers/{ans.name}: {e}", file=sys.stderr)
    if not notes and not answers:
        print("Inbox empty.")
    return failures


def cmd_new(args: argparse.Namespace) -> None:
    new_spec(Path(args.note).read_text() if args.note else sys.stdin.read())


def cmd_answer(args: argparse.Namespace) -> None:
    answer_spec(Path(args.spec), args.answers)


def cmd_inbox(args: argparse.Namespace) -> None:
    if process_inbox():
        raise SystemExit(1)


def _report(path: Path, spec: dict) -> None:
    print(f"Wrote {path.relative_to(ROOT)}")
    for i, q in enumerate(spec["open_questions"], 1):
        print(f"  Q{i}: {q}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="factory.intake", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_new = sub.add_parser("new", help="Turn a voice note into a new spec")
    p_new.add_argument("note", nargs="?", help="Path to note text (default: stdin)")
    p_new.set_defaults(func=cmd_new)
    p_ans = sub.add_parser("answer", help="Answer a spec's open questions and revise it")
    p_ans.add_argument("spec")
    p_ans.add_argument("answers")
    p_ans.set_defaults(func=cmd_answer)
    p_inbox = sub.add_parser("inbox", help="Process every note and answer file in inbox/")
    p_inbox.set_defaults(func=cmd_inbox)
    args = parser.parse_args(argv)
    SPECS_DIR.mkdir(exist_ok=True)
    args.func(args)


if __name__ == "__main__":
    main()
