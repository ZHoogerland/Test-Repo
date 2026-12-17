"""Kill switch and audit trail.

Kill switch: the factory does nothing while either is set
  - repo variable FACTORY_PAUSED=true (Settings -> Secrets and variables -> Actions -> Variables)
  - a file named PAUSED at the repo root (the factory writes this itself when it
    detects tampering; delete it to resume)

Audit trail: every station action is appended to audit/log.jsonl, one JSON
object per line, with the time, the Actions run and what happened.
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAUSE_FILE = ROOT / "PAUSED"
AUDIT_LOG = ROOT / "audit" / "log.jsonl"


def paused() -> str | None:
    """Return why the factory is paused, or None."""
    if os.environ.get("FACTORY_PAUSED", "").strip().lower() in {"1", "true", "yes"}:
        return "repo variable FACTORY_PAUSED is set"
    if PAUSE_FILE.exists():
        return f"PAUSED file: {PAUSE_FILE.read_text().strip() or 'no reason given'}"
    return None


def pause(reason: str) -> None:
    PAUSE_FILE.write_text(reason.strip() + "\n")
    audit("guard", "paused", reason=reason)


def audit(station: str, action: str, **fields) -> None:
    entry = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run": os.environ.get("GITHUB_RUN_ID"),
        "station": station,
        "action": action,
        **fields,
    }
    AUDIT_LOG.parent.mkdir(exist_ok=True)
    with AUDIT_LOG.open("a") as f:
        f.write(json.dumps(entry, default=str) + "\n")


def main() -> None:
    """`python -m factory.guard` prints paused=true|false for the workflow."""
    reason = paused()
    print(f"paused={'true' if reason else 'false'}")
    if reason:
        print(f"Factory paused: {reason}", file=sys.stderr)


if __name__ == "__main__":
    main()
