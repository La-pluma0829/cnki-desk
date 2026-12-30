import pytest


@pytest.fixture(autouse=True)
def isolated_configuration(monkeypatch):
    for name in ("HOST", "API_TOKEN", "ALLOWED_HOSTS", "SYNC_ROOT", "ENGINE"):
        monkeypatch.delenv("CNKI_DESK_" + name, raising=False)
    monkeypatch.delenv("UVICORN_HOST", raising=False)
