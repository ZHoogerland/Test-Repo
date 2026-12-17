import pytest


@pytest.fixture(autouse=True)
def _isolated_audit_log(tmp_path, monkeypatch):
    """Keep tests from writing to the real audit trail or pause file."""
    import factory.guard as g
    monkeypatch.setattr(g, "AUDIT_LOG", tmp_path / "audit" / "log.jsonl")
    monkeypatch.setattr(g, "PAUSE_FILE", tmp_path / "PAUSED")
    monkeypatch.delenv("FACTORY_PAUSED", raising=False)
