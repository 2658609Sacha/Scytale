"""The Jira integration against its built-in mock."""
import csv

import pytest
import requests

import main
from integrations.jira import JiraExtractor, JiraTransformer
from integrations.jira.transform import parse_timestamp, to_iso
from integrations.mock import FakeSession, make_response
from utils import load_json


def issue(**fields):
    return {"key": "DEMO-1", "fields": {"created": "2026-03-01T00:00:00.000+0000", **fields}}


def transform(record):
    return JiraTransformer("unused").transform_record(record)


# --------------------------------------------------------------------------- #
# Extractor
# --------------------------------------------------------------------------- #
def test_retries_the_429_then_follows_both_pages(tmp_path, sleeps):
    extractor = JiraExtractor(tmp_path, mock=True)
    records = extractor.run()

    assert [r["key"] for r in records] == [f"DEMO-{n}" for n in (8, 7, 6, 5, 4, 3, 2)]
    assert sleeps == [1]  # Retry-After: 0, plus the one-second margin
    tokens = [params.get("nextPageToken") for _, params in extractor.session.calls]
    assert tokens == [None, None, "mock-page-2"]


def test_request_is_bounded_and_names_its_fields(tmp_path):
    extractor = JiraExtractor(tmp_path, project="abc", max_issues=500, mock=True)
    extractor.run()
    path, params = extractor.session.calls[0]
    assert path == "/rest/api/3/search/jql"
    assert params["jql"] == 'project = "ABC" ORDER BY created DESC'
    assert params["maxResults"] == "100"
    assert "resolutiondate" in params["fields"]


def test_stops_once_max_issues_is_reached(tmp_path):
    extractor = JiraExtractor(tmp_path, max_issues=3, mock=True)
    assert len(extractor.run()) == 3
    assert len(extractor.session.calls) == 2  # the 429 and the first page


def test_reruns_refresh_saved_issues(tmp_path):
    saved = tmp_path / "extract" / "issues" / "DEMO" / "DEMO-8.json"
    JiraExtractor(tmp_path, mock=True).run()
    saved.write_text('{"key": "stale"}', encoding="utf-8")
    JiraExtractor(tmp_path, mock=True).run()
    assert load_json(saved)["key"] == "DEMO-8"


def test_repeated_page_token_does_not_loop_forever(tmp_path):
    session = FakeSession(lambda path, params: make_response(200, {"issues": [], "nextPageToken": "same"}))
    with pytest.raises(RuntimeError, match="same page token"):
        JiraExtractor(tmp_path, project="ABC", session=session).run()


def test_wrong_site_is_an_error_not_an_empty_report(tmp_path):
    session = FakeSession(lambda path, params: make_response(404))
    with pytest.raises(requests.HTTPError, match="JIRA_BASE_URL"):
        JiraExtractor(tmp_path, project="ABC", session=session).run()


def test_missing_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("JIRA_EMAIL", "me@example.com")
    with pytest.raises(ValueError, match="JIRA_BASE_URL, JIRA_API_TOKEN"):
        main.main(["jira", "--project", "ABC", "--output-dir", str(tmp_path)])


def test_credentials_are_sent_as_basic_auth_over_https_only(tmp_path):
    def build(base_url):
        return JiraExtractor(tmp_path, project="ABC", base_url=base_url, email="me@example.com",
                             api_token="secret").build_session()

    assert build("https://site.atlassian.net/").auth == ("me@example.com", "secret")
    with pytest.raises(ValueError, match="https://"):
        build("http://site.atlassian.net")


def test_project_or_jql_is_required_and_checked(tmp_path):
    with pytest.raises(ValueError, match="--project"):
        JiraExtractor(tmp_path)
    with pytest.raises(ValueError, match="Invalid Jira project key"):
        JiraExtractor(tmp_path, project="../secrets")
    assert JiraExtractor(tmp_path, jql="assignee = currentUser()").scope == "custom_jql"


# --------------------------------------------------------------------------- #
# Transformer
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("raw, expected", [
    ("2026-03-12T09:15:30.000+0200", "2026-03-12T07:15:30Z"),
    ("2026-03-08T23:45:00.000-0500", "2026-03-09T04:45:00Z"),  # the date changes too
    ("2026-03-05T08:00:00+0000", "2026-03-05T08:00:00Z"),
    (None, None),
])
def test_timestamps_become_utc(raw, expected):
    assert to_iso(parse_timestamp(raw)) == expected


def test_null_fields():
    row = transform(issue(summary=None, assignee=None, reporter=None, priority=None, resolutiondate=None))
    assert row["assignee"] == "Unassigned"
    assert (row["summary"], row["IS_DONE"]) == ("", False)
    assert [row[c] for c in ("reporter", "priority", "resolved", "resolution_days")] == [None] * 4


def test_resolution_days_and_done():
    done = {"name": "Won't Fix", "statusCategory": {"key": "done"}}
    row = transform(issue(status=done, resolutiondate="2026-03-02T12:00:00.000+0000"))
    assert row["resolution_days"] == 1.5
    assert row["IS_DONE"] is True


def test_malformed_records_are_skipped(tmp_path):
    records = [issue(), {"key": "DEMO-2"}, issue(created="yesterday"), issue(created=None)]
    assert len(JiraTransformer(tmp_path).run(records)) == 1


# --------------------------------------------------------------------------- #
# End to end
# --------------------------------------------------------------------------- #
def test_end_to_end(tmp_path):
    main.main(["jira", "--mock", "--output-dir", str(tmp_path)])

    out = tmp_path / "jira"
    assert len(load_json(out / "extract" / "extract.json")) == 7
    assert load_json(out / "extract" / "failed_issues.json") == []
    with (out / "report" / "report.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = {row["issue_key"]: row for row in csv.DictReader(f)}
    assert list(rows["DEMO-8"]) == JiraTransformer.columns
    assert rows["DEMO-8"]["summary"] == "Export fails for customer names like “Zoë Müller” 🚀"
    assert rows["DEMO-8"]["assignee"] == "Unassigned"
    assert rows["DEMO-6"]["priority"] == ""
    assert rows["DEMO-6"]["resolution_days"] == "1.5"
    assert sum(row["IS_DONE"] == "True" for row in rows.values()) == 4


def test_parquet_report(tmp_path):
    pandas = pytest.importorskip("pandas")
    pytest.importorskip("pyarrow")
    main.main(["jira", "--mock", "--format", "parquet", "--output-dir", str(tmp_path)])
    frame = pandas.read_parquet(tmp_path / "jira" / "report" / "report.parquet")
    assert list(frame.columns) == JiraTransformer.columns
    assert len(frame) == 7
