"""The retry and run() behaviour every integration inherits."""
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest
import requests

from extract import BaseExtractor, retry_after_seconds
from integrations.mock import FakeSession, make_response
from utils import load_json

URL = "https://api.example.com/items"


class DemoExtractor(BaseExtractor):
    """The smallest possible integration, using only default hooks."""

    scope = "demo"

    @classmethod
    def add_arguments(cls, parser):
        pass

    @classmethod
    def from_args(cls, args, out_dir):
        return cls(out_dir)

    def build_session(self):
        raise ValueError("no credentials")

    def paginate(self, url, params=None, items_key=None):
        yield from self.get(url, params).json()

    def list_items(self):
        return list(self.paginate(URL))

    def item_id(self, item):
        return item["id"]


def demo(tmp_path, *first, body=None):
    session = FakeSession(lambda path, params: make_response(200, body or []), first=first)
    return DemoExtractor(tmp_path, session=session)


def test_network_and_server_errors_are_retried_with_backoff(tmp_path, sleeps):
    extractor = demo(tmp_path, requests.ConnectionError("dropped"), make_response(503))
    assert extractor.get(URL).status_code == 200
    assert sleeps == [2, 4]


@pytest.mark.parametrize("failure, expected", [
    (requests.Timeout("slow"), requests.Timeout),
    (make_response(500), requests.HTTPError),
    (make_response(429, headers={"Retry-After": "5"}), requests.HTTPError),
])
def test_gives_up_after_max_retries(tmp_path, failure, expected):
    extractor = demo(tmp_path, *[failure] * 3)
    with pytest.raises(expected):
        extractor.get(URL)
    assert len(extractor.session.calls) == 3


def test_rate_limit_waits_as_long_as_the_server_asks(tmp_path, sleeps):
    demo(tmp_path, make_response(429, headers={"Retry-After": "7"})).get(URL)
    assert sleeps == [8]


def test_404_is_returned_to_the_caller(tmp_path):
    assert demo(tmp_path, make_response(404)).get(URL).status_code == 404


@pytest.mark.parametrize("status", [304, 400, 401])
def test_other_statuses_raise_without_a_retry(tmp_path, status):
    extractor = demo(tmp_path, make_response(status))
    with pytest.raises(requests.HTTPError):
        extractor.get(URL)
    assert len(extractor.session.calls) == 1


def test_retry_after_formats():
    def seconds(value):
        return retry_after_seconds(make_response(429, headers={"Retry-After": value}))

    in_a_minute = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=60), usegmt=True)
    assert seconds("0") == 0
    assert 50 < seconds(in_a_minute) <= 60
    assert seconds("soon") is None
    assert retry_after_seconds(make_response(429)) is None


def test_default_hooks_save_items_unchanged(tmp_path):
    items = [{"id": 1}, {"id": 2}]
    assert demo(tmp_path, body=items).run() == items
    assert load_json(tmp_path / "extract" / "items.json") == items
    assert load_json(tmp_path / "extract" / "items" / "demo" / "2.json") == {"id": 2}
    assert load_json(tmp_path / "extract" / "extract.json") == items


def test_missing_credentials_fail_before_anything_is_written(tmp_path):
    with pytest.raises(ValueError, match="no credentials"):
        DemoExtractor(tmp_path).run()
    assert list(tmp_path.iterdir()) == []
