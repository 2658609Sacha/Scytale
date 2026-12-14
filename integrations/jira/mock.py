"""Sample Jira responses for `--mock`, so the integration runs without a Jira site."""
from __future__ import annotations

from pathlib import Path

from integrations.mock import FakeSession, make_response
from utils import load_json

MOCK_DATA = Path(__file__).parent / "mock_data"


def build_mock_session() -> FakeSession:
    """Serve two pages of issues, after one 429 that exercises the shared retry code."""
    first_page = load_json(MOCK_DATA / "search_page_1.json")
    second_page = load_json(MOCK_DATA / "search_page_2.json")
    pages = {None: first_page, first_page["nextPageToken"]: second_page}

    def handler(path: str, params: dict):
        if path != "/rest/api/3/search/jql":
            return make_response(404, {"errorMessages": [f"No mock for {path}"]})
        page = pages.get(params.get("nextPageToken"))
        if page is None or not params.get("jql"):
            return make_response(400, {"errorMessages": ["Invalid search request"]})
        return make_response(200, page)

    rate_limited = make_response(429, {"errorMessages": ["Rate limit exceeded"]}, {"Retry-After": "0"})
    return FakeSession(handler, first=[rate_limited])
