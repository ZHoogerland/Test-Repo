from factory.intake import next_id, read_note_from_spec, render_spec, slugify

SPEC = {
    "title": "Dog walk tracker", "slug": "dog-walk-tracker",
    "goal": "Log walks.", "audience": "Me.",
    "must_haves": ["Start/stop a walk"], "nice_to_haves": [], "out_of_scope": [],
    "done_when": ["A walk is saved with duration"], "assumptions": [],
    "open_questions": ["Phone or watch?"],
}


def test_render_round_trips_note_and_sets_status():
    md = render_spec(SPEC, "  um so like a dog walk thing  ", "0001")
    assert "status: needs-answers" in md
    assert "- [ ] A walk is saved with duration" in md
    assert read_note_from_spec(md) == "um so like a dog walk thing"


def test_ready_when_no_questions():
    md = render_spec({**SPEC, "open_questions": []}, "note", "0002")
    assert "status: ready" in md


def test_next_id_and_slug(tmp_path):
    assert next_id(tmp_path) == "0001"
    (tmp_path / "0007-x.md").write_text("")
    assert next_id(tmp_path) == "0008"
    assert slugify("Dog Walk / Tracker!") == "dog-walk-tracker"
