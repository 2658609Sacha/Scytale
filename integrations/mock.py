"""A fake HTTP session, used by `--mock` modes and by the tests. Nothing here touches the network."""
from __future__ import annotations

import json
from typing import Callable
from urllib.parse import parse_qsl, urlsplit

import requests


def make_response(status: int = 200, body=None, headers: dict | None = None,
                  url: str = "") -> requests.Response:
    """Build a real requests.Response, so .json(), .links and raise_for_status() all work."""
    resp = requests.Response()
    resp.status_code = status
    resp.url = url
    resp.encoding = "utf-8"
    resp.headers.update(headers or {})
    resp._content = json.dumps({} if body is None else body).encode("utf-8")
    return resp


class FakeSession:
    """Stands in for requests.Session.

    handler(path, params) returns the response for a request; params holds strings and
    includes anything in the URL's query string. Entries in `first` are used up before the
    handler is called: a response is returned, an exception is raised. Every request is
    recorded in `calls` as (path, params).
    """

    def __init__(self, handler: Callable[[str, dict], requests.Response], first=()) -> None:
        self.handler = handler
        self.first = list(first)
        self.calls: list[tuple[str, dict]] = []

    def get(self, url: str, params: dict | None = None, timeout=None) -> requests.Response:
        parts = urlsplit(url)
        merged = dict(parse_qsl(parts.query))
        merged.update({key: str(value) for key, value in (params or {}).items()})
        self.calls.append((parts.path, merged))

        if self.first:
            queued = self.first.pop(0)
            if isinstance(queued, Exception):
                raise queued
            return queued
        return self.handler(parts.path, merged)
