import json

from factory.signal import (answer_schema, decide, load_rubric, ready_to_propose, requesters, score,
                            score_file)

RUBRIC = load_rubric("donation-day")
BEST = {"vision_fit": "core", "who_benefits": "pickup_nonprofits", "problem_evidence": "real_incident_with_numbers",
        "effort": "one_or_two_prs", "risk": "none"}


def entry(theme, who, kind="feature", status="parked", answers=None):
    return {"theme": theme, "requester": who, "kind": kind, "status": status, "answers": answers or BEST,
            "summary": "s", "quote": "q", "note": "n", "source": "x.txt"}


def test_rubric_weights_add_to_100_and_schema_matches():
    assert sum(c["weight"] for c in RUBRIC["criteria"].values()) + RUBRIC["demand"]["weight"] == 100
    schema = answer_schema(RUBRIC)
    assert set(schema["properties"]["answers"]["required"]) == set(RUBRIC["criteria"])


def test_score_is_deterministic_and_demand_counts_people():
    one, _ = score(BEST, 1, RUBRIC)
    five, parts = score(BEST, 5, RUBRIC)
    assert (one, five) == (84, 100) and parts["demand"] == 20
    entries = [entry("route-sheet", "a@x"), entry("route-sheet", "A@x"), entry("route-sheet", "b@y"),
               entry("other", "c@z"), entry("route-sheet", "unknown")]
    assert requesters("route-sheet", entries) == 2


def test_decide():
    sig = {"kind": "feature", "non_goal": False}
    assert decide(sig, 70, RUBRIC) == "proposed"
    assert decide(sig, 40, RUBRIC) == "parked"
    assert decide({**sig, "non_goal": True}, 90, RUBRIC) == "rejected"
    assert decide({"kind": "bug", "non_goal": False}, None, RUBRIC) == "proposed"
    assert decide({"kind": "praise", "non_goal": False}, None, RUBRIC) == "noted"


def test_parked_theme_proposed_once_enough_people_ask():
    weak = {**BEST, "vision_fit": "supports", "who_benefits": "donors", "problem_evidence": "opinion"}
    entries = [entry("sms-reminders", "a@x", answers=weak)]
    assert score(weak, 1, RUBRIC)[0] < RUBRIC["threshold"]
    assert ready_to_propose(entries, RUBRIC) == []
    entries += [entry("sms-reminders", f"{i}@x", answers=weak) for i in range(4)]
    assert ready_to_propose(entries, RUBRIC) == ["sms-reminders"]


def test_score_file_with_fake_model(tmp_path):
    fb = tmp_path / "email-1.txt"
    fb.write_text("From UCP: we spend $4k a month on postcards, can you replace them?")

    def fake_ask(system, user, schema):
        assert "postcards" in user and "Donation Day" in system
        return {"kind": "feature", "theme": "Replace Mailers", "requester": "ucp@example.org",
                "summary": "s", "quote": "q", "non_goal": False, "note": "n", "answers": BEST}
    ledger = tmp_path / "ledger.jsonl"
    e = score_file(fb, RUBRIC, ledger=ledger, ask=fake_ask)
    assert e["theme"] == "replace-mailers" and e["status"] == "proposed" and e["score"] == 84
    assert json.loads(ledger.read_text())["score"] == 84
