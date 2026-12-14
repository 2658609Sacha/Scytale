"""Fixtures applied to every test: no network, no real waiting, no real credentials."""
import pytest
import requests

import extract
import main


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("A test tried to use the network")

    monkeypatch.setattr(requests.Session, "request", no_network)
    monkeypatch.setattr(main, "load_dotenv", lambda: None)  # ignore the developer's own .env
    for name in ("GITHUB_TOKEN", "JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """Record the waits requested by the retry code instead of sleeping."""
    waits = []
    monkeypatch.setattr(extract.time, "sleep", waits.append)
    return waits
