import pytest

import config


@pytest.fixture(autouse=True)
def _no_propline_calls(monkeypatch):
    """Las pruebas nunca consultan PropLine, aunque haya clave en .env."""
    monkeypatch.setattr(config, "PROPLINE_API_KEY", "")
