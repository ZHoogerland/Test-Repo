"""Signal station: user feedback in, scored proposals out, you approve.

    python -m factory.signal score     # score everything in inbox/signals/
    python -m factory.signal sync      # open issues for proposals; move approved ones to inbox/

Feedback (emails, call transcripts, Slack messages, outreach replies) goes in
inbox/signals/ as text files. For each one:

  1. A model answers the rubric's fixed multiple-choice questions
     (vision/<product>.rubric.json). It does not score or decide anything.
  2. Code computes the score: weighted answers, plus demand, which is the
     number of distinct people who asked for the same theme (from the ledger).
  3. Code decides:  non-goal -> rejected   bug -> proposed (fast lane)
                    score >= threshold -> proposed   else -> parked
     A parked theme is proposed later if enough other people ask for it.
  4. Each proposal becomes a GitHub issue labelled factory:proposal.
     You approve by commenting /approve (only the repo owner counts), or
     reject by closing it. Approved proposals become an inbox note, and the
     rest of the factory takes it from there.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

from factory.guard import audit
from factory.llm import call_json

ROOT = Path(__file__).resolve().parent.parent
SIGNALS_IN = ROOT / "inbox" / "signals"
LEDGER = ROOT / "signals" / "ledger.jsonl"
PROPOSALS = ROOT / "signals" / "proposals.json"
PRODUCT = os.environ.get("FACTORY_PRODUCT", "donation-day")
KINDS = ["feature", "bug", "question", "praise", "noise"]


def load_rubric(product: str = PRODUCT) -> dict:
    return json.loads((ROOT / "vision" / f"{product}.rubric.json").read_text())


def answer_schema(rubric: dict) -> dict:
    answers = {name: {"type": "string", "enum": sorted(c["answers"])} for name, c in rubric["criteria"].items()}
    props = {
        "kind": {"type": "string", "enum": KINDS},
        "theme": {"type": "string"},
        "requester": {"type": "string"},
        "summary": {"type": "string"},
        "quote": {"type": "string"},
        "non_goal": {"type": "boolean"},
        "note": {"type": "string"},
        "answers": {"type": "object", "properties": answers, "required": sorted(answers),
                    "additionalProperties": False},
    }
    return {"type": "object", "properties": props, "required": sorted(props), "additionalProperties": False}


def read_ledger(ledger: Path = LEDGER) -> list[dict]:
    if not ledger.exists():
        return []
    return [json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]


def requesters(theme: str, entries: list[dict]) -> int:
    return len({e["requester"].strip().lower() for e in entries
                if e["theme"] == theme and e["kind"] in {"feature", "bug"}
                and e["requester"].strip().lower() not in {"", "unknown"}}) or 1


def score(answers: dict, demand_count: int, rubric: dict) -> tuple[int, dict]:
    """Deterministic score out of 100 and its breakdown."""
    parts = {}
    for name, c in rubric["criteria"].items():
        parts[name] = round(c["weight"] * c["answers"][answers[name]], 1)
    d = rubric["demand"]
    parts["demand"] = round(d["weight"] * min(1.0, demand_count / d["full_at_requesters"]), 1)
    return round(sum(parts.values())), parts


def decide(sig: dict, total: int | None, rubric: dict) -> str:
    if sig["kind"] in {"question", "praise", "noise"}:
        return "noted"
    if sig["non_goal"]:
        return "rejected"
    if sig["kind"] == "bug":
        return "proposed"
    return "proposed" if total >= rubric["threshold"] else "parked"


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "misc"


def score_file(path: Path, rubric: dict, ledger: Path = LEDGER, ask=call_json) -> dict:
    entries = read_ledger(ledger)
    themes = sorted({e["theme"] for e in entries})
    system = (Path(__file__).parent / "prompts" / "signal.md").read_text().format(
        vision=(ROOT / rubric["vision"]).read_text())
    questions = "\n".join(f"- {n}: {c['question']} Answers: {', '.join(c['answers'])}"
                          for n, c in rubric["criteria"].items())
    user = (f"<rubric_questions>\n{questions}\n</rubric_questions>\n"
            f"<existing_themes>{', '.join(themes) or 'none yet'}</existing_themes>\n"
            f"<feedback source=\"{path.name}\">\n{path.read_text()}\n</feedback>")
    sig = ask(system, user, answer_schema(rubric))
    sig["theme"] = slugify(sig["theme"])
    entry = {"source": path.name, **{k: sig[k] for k in ("kind", "theme", "requester", "summary", "quote", "note")}}
    with_this = entries + [entry]
    total, parts = (None, {})
    if sig["kind"] in {"feature", "bug"} and not sig["non_goal"]:
        total, parts = score(sig["answers"], requesters(sig["theme"], with_this), rubric)
    entry.update(answers=sig["answers"], non_goal=sig["non_goal"], score=total, breakdown=parts,
                 status=decide(sig, total, rubric))
    ledger.parent.mkdir(parents=True, exist_ok=True)
    with ledger.open("a") as f:
        f.write(json.dumps(entry) + "\n")
    audit("signal", entry["status"], theme=entry["theme"], score=total, source=path.name)
    print(f"{path.name}: {entry['kind']} / {entry['theme']} -> {entry['status']}"
          + (f" (score {total})" if total is not None else ""))
    return entry


def cmd_score() -> int:
    rubric = load_rubric()
    failures = 0
    files = sorted(p for p in SIGNALS_IN.glob("*") if p.is_file() and p.suffix in {".txt", ".md"})
    for p in files:
        try:
            score_file(p, rubric)
            p.unlink()
        except Exception as e:  # noqa: BLE001 - keep the file for the next run
            failures += 1
            print(f"Skipped {p.name}: {e}", file=sys.stderr)
    if not files:
        print("No new signals.")
    return failures


# ---------- proposals as GitHub issues ----------

def proposal_body(theme: str, entries: list[dict]) -> str:
    latest = [e for e in entries if e["theme"] == theme][-1]
    asks = [e for e in entries if e["theme"] == theme and e["kind"] in {"feature", "bug"}]
    quotes = "\n".join(f"> {e['quote']}\n> — {e['requester']} ({e['source']})" for e in asks[-5:] if e["quote"])
    parts = "\n".join(f"| {k} | {v} |" for k, v in latest.get("breakdown", {}).items())
    score_line = "Bug fast lane (not scored)." if latest["kind"] == "bug" else f"**Score {latest['score']}**"
    return (f"{latest['summary']}\n\n{score_line} · {len(asks)} request(s)\n\n"
            + (f"| part | points |\n|---|---|\n{parts}\n\n" if parts else "")
            + f"**What would be built:** {latest['note']}\n\n{quotes}\n\n"
            "Comment `/approve` to send this to the factory, or close the issue to reject it.\n")


def ready_to_propose(entries: list[dict], rubric: dict) -> list[str]:
    """Themes whose latest scoring is 'proposed', or a parked theme that demand has lifted."""
    themes = []
    for theme in dict.fromkeys(e["theme"] for e in entries):
        latest = [e for e in entries if e["theme"] == theme][-1]
        if latest.get("status") == "proposed":
            themes.append(theme)
        elif latest.get("status") == "parked" and latest.get("answers"):
            total, _ = score(latest["answers"], requesters(theme, entries), rubric)
            if total >= rubric["threshold"]:
                themes.append(theme)
    return themes


def cmd_sync() -> None:
    from factory.build import github, repo

    rubric = load_rubric()
    entries = read_ledger()
    proposals = json.loads(PROPOSALS.read_text()) if PROPOSALS.exists() else {}
    for theme in ready_to_propose(entries, rubric):
        if theme in proposals:
            continue
        issue = github("POST", f"/repos/{repo()}/issues", {
            "title": f"[proposal] {theme.replace('-', ' ')}",
            "body": proposal_body(theme, entries), "labels": ["factory:proposal"]})
        proposals[theme] = {"issue": issue["number"], "status": "open"}
        audit("signal", "proposed", theme=theme, issue=issue["number"])
        print(f"Proposed {theme}: issue #{issue['number']}")

    for theme, p in proposals.items():
        if p["status"] != "open":
            continue
        issue = github("GET", f"/repos/{repo()}/issues/{p['issue']}")
        comments = github("GET", f"/repos/{repo()}/issues/{p['issue']}/comments?per_page=100")
        if any(c["body"].strip().lower().startswith("/approve") and c["author_association"] == "OWNER"
               for c in comments):
            asks = [e for e in entries if e["theme"] == theme and e["note"]]
            note = asks[-1]["note"] + "\n\nRequested by: " + ", ".join(sorted({e["requester"] for e in asks}))
            note += (f"\n\nThis is for the {PRODUCT} product (vision: vision/{PRODUCT}.md); "
                     f"build it in projects/{PRODUCT}/.")
            (ROOT / "inbox" / f"signal-{theme}.txt").write_text(note + "\n")
            github("POST", f"/repos/{repo()}/issues/{p['issue']}/comments",
                   {"body": "Approved. Sent to the factory inbox."})
            github("PATCH", f"/repos/{repo()}/issues/{p['issue']}", {"state": "closed"})
            p["status"] = "approved"
            audit("signal", "approved", theme=theme, issue=p["issue"])
            print(f"Approved {theme}")
        elif issue["state"] == "closed":
            p["status"] = "rejected"
            audit("signal", "rejected_by_owner", theme=theme, issue=p["issue"])
    PROPOSALS.parent.mkdir(parents=True, exist_ok=True)
    PROPOSALS.write_text(json.dumps(proposals, indent=2) + "\n")


def main(argv: list[str] | None = None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["score"]:
        raise SystemExit(1 if cmd_score() else 0)
    if argv[:1] == ["sync"]:
        cmd_sync()
        return
    raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
