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


def test_inbox_items_ignores_gitkeep_and_bad_answer_names(tmp_path):
    from factory.intake import inbox_items
    (tmp_path / ".gitkeep").write_text("")
    (tmp_path / "b.txt").write_text("x")
    (tmp_path / "a.md").write_text("x")
    (tmp_path / "answers").mkdir()
    (tmp_path / "answers" / "0003.txt").write_text("yes")
    (tmp_path / "answers" / "notes.txt").write_text("?")
    notes, answers = inbox_items(tmp_path)
    assert [p.name for p in notes] == ["a.md", "b.txt"]
    assert [p.name for p in answers] == ["0003.txt"]


def test_process_inbox_deletes_only_on_success(tmp_path, monkeypatch):
    import factory.intake as intake
    (tmp_path / "good.txt").write_text("good idea")
    (tmp_path / "bad.txt").write_text("bad idea")

    def fake_new_spec(note, source=None):
        if note == "bad idea":
            raise RuntimeError("api down")
    monkeypatch.setattr(intake, "new_spec", fake_new_spec)
    assert intake.process_inbox(tmp_path) == 1
    assert not (tmp_path / "good.txt").exists()
    assert (tmp_path / "bad.txt").exists()
